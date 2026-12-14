# Spec 011：按需动态粗糙/镜面间接反射（`r.BrickGI.SpecularGI`）、`10m` 精化 ScreenTrace 与分级画质预设

| 属性 | 值 |
| :--- | :--- |
| **Spec ID** | `011-ondemand-specular-gi-and-quality-tiers` |
| **状态** | `Implemented & Verified`（AC 5 / 5 全部通过；Default / Tier 0 / Tier 2 Ultra 全部 `GI_ERR = 0`） |
| **目标引擎** | UE 5.9.0（`PCD3D_SM6` + `PCD3D_ES3_1`，**0 行引擎源码修改**） |
| **设计原则** | **所有高画质特性严格 CVar 门控（默认关闭 = 0.000 ms、0 B 额外显存）**，支持一键按设备档位开启 |
| **依赖前置** | Spec 010（V8：`0.136 ms SM6 / 0.129 ms ES31`，`20.07 MB` VRAM） |

---

## 1. 背景与动机（Why）

Spec 010 已将漫反射 GI 压至极致（`0.136 ms SM6 / 0.129 ms ES31`、`20.07 MB` 显存）。面向高配移动旗舰与 PC Ultra 档位，需要补齐两项进阶能力，同时**绝不拖累中低端移动默认档位的一分一毫性能与显存**：

1. **动态镜面/粗糙间接反射（Dynamic Glossy Specular GI）**：金属、绣金徽章、抛光大理石等光滑材质（`Roughness <= 0.45`）此前缺少实时动态反射，仍依赖静态 Reflection Capture。
2. **远距 `10m` 高精度 ScreenTrace**：在大跨度大厅/长廊下提供 16-step `10m` + 2-step 二分精化追踪。
3. **生产级一键分档（`r.BrickGI.QualityTier`）**：让项目无需手动组合十几个 CVar，即可在 **Mobile Low/Mid（Tier 0） / Mobile High（Tier 1） / PC Ultra（Tier 2）** 间一键切换。

---

## 2. 新增 CVar 契约（全按需开启）

| CVar | 默认值 | 说明 |
| :--- | :---: | :--- |
| `r.BrickGI.SpecularGI` | **`0`** | `0` = 关闭（**0.000 ms、0 B 显存、不编译进 Composite PS**）；`1` = 开启 Half-Res 动态镜面/光滑间接反射 |
| `r.BrickGI.SpecularIntensity` | `1.0` | 间接镜面反射倍率 |
| `r.BrickGI.SpecularMaxRoughness` | **`0.45`** | 粗糙度截断阈值（对齐 Lumen `0.40` 光滑阈值，粗糙砖石/灰泥零浪费且零噪点） |
| `r.BrickGI.ScreenTraceQuality` | **`0`** | `0` = 8-step `4.8m` 移动极速默认；`1` = 16-step `10.0m` + 2-step 二分命中精化 |
| `r.BrickGI.QualityTier` | **`-1`** | `-1` = 手动 CVar（默认，100% 向后兼容）；`0` = Mobile Low/Mid；`1` = Mobile High；`2` = PC/Ultra（自动开 `STQual=1 + SpecularGI=1`） |

---

## 3. 验收标准（Acceptance Criteria）

| ID | 验收项 | 目标标准 | 实测结果 |
| :--- | :--- | :--- | :--- |
| **AC-1** | 默认档位零回归 | `SpecularGI=0, STQual=0` 下耗时与显存 100% 持平 V8 | **PASS**：SM6 **`0.136 ms`**、VRAM **`20.069 MB`**（`0.000 ms / 0 B` 回归） |
| **AC-2** | Mobile Tier 0 极限省电 | ES31 Tier 0 稳态耗时低于 `0.12 ms` | **PASS**：ES31 Tier 0 活跃帧 **`0.116 ms`**（`LightInterval=2` 均摊仅 **`0.090 ms`**！） |
| **AC-3** | Ultra 档位光滑金属实时反射 | Sponza Case 1 蓝帷幔绣金徽章实时反射发光青龙，且粗糙砖墙无塑料噪点 | **PASS**：绣金徽章真实反光，粗糙砖墙 100% 哑光零噪点，Emissive 收敛至 **`143.0%`** |
| **AC-4** | 双端零漏光 + 零报错 | SM6 & ES31 Ultra 全部 `GI_ERR = 0` 且 Zone 2 `0.5m` 薄墙零漏光 | **PASS**：7/7 运行 `GI_ERR = 0`，SM6/ES31 Zone 2 `R/B = 0.447 / 0.449`（**零漏光**） |
| **AC-5** | Ultra 额外开销可控 | Ultra 相比默认档位增量在合理范围 | **PASS**：`FinalGather` 仅 `+0.005 ~ +0.007 ms`（纯哑光场景早退 `0.000 ms`），增量显存 `+0.879 MB`（`SpecularHistory`） |

# BrickGIProject Spec 索引与开发追踪规范

本目录采用 **Spec-Driven Development（规格驱动开发）** 模式，将项目的技术调研、需求规格、详细架构设计、架构决策（ADR）、任务进度与实测验证报告以纯 Markdown + 归档截图的方式随代码库版本化管理，方便团队进行 **Design Review**、**里程碑跟踪** 与 **性能回归对比**。

---

## 1. Spec 清单与当前状态

| Spec ID | 特性名称 | 状态 | 目标引擎 | 负责人 / 评审状态 | 入口文档 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **001** | **MobileBrickGI（UE 5.8.4 移动端纯动态体素全局光照插件）** | `Implemented & Verified` | UE 5.8.4 (`ES3_1` + `SM6`) | 基线已提交 `v0.1.0-verified` | [001-mobile-brickgi/spec.md](./001-mobile-brickgi/spec.md) |
| **002** | **VoxelRT 启发式无除法整数 HDDA 与 256 KB 叶子层位图优化实验** | `Implemented & Verified` | UE 5.8.4 (`ES3_1` + `SM6`) | Round 3 双端验收通过 (`v0.2.0-voxelrt-ab`) | [002-voxelrt-hdda-optimization/spec.md](./002-voxelrt-hdda-optimization/spec.md) |
| **003** | **Brixelizer GI 启发式 L1 SH 方向探针与半分辨率双边上采样** | `Implemented & Verified`（AC 3 / 5 通过，AC-3 部分通过，AC-4 未证实） | UE 5.8.4 (`ES3_1` + `SM6`) | A/B 双端实测完成 (`v0.3.0-brixel-ab`) | [003-brixelizer-l1sh-halfres/spec.md](./003-brixelizer-l1sh-halfres/spec.md) |
| **004** | **世界空间预积分八面体辐照度探针（`r.BrickGI.Octa` v2 + SH3/Stochastic 优化）** | `Implemented & Verified`（AC-1 / 2 / 5 通过；SH3 预卷积 + `2×2` 随机 1-probe 使 `Integrate` 降至 `0.017 ms`，全链逼近标量基线） | UE 5.8.4 (`ES3_1` + `SM6`) | v2 与 Lumen 启发优化实测完成 (`v0.4.2-octa-lumen-opts`) | [004-octa-directional-probes/spec.md](./004-octa-directional-probes/spec.md) |
| **005** | **移动端友好型 Lumen Adaptive Screen Probes（`r.BrickGI.AdaptiveProbes`）** | `Implemented & Verified`（AC 5 / 5 全部通过；100% 1D Buffer 原子 + `≤ 6` UAV + `DispatchIndirect`；彻底修复浮雕墙 `16 px` 斑块，`P90-P10` `+31.5%~+34.7%` 超越标量基线；3 Pass 仅 `0.009–0.014 ms`） | UE 5.8.4 (`ES3_1` + `SM6`) | 双端 5 模式实测验收通过 (`v0.5.0-adaptive-probes`) | [005-lumen-adaptive-probes/spec.md](./005-lumen-adaptive-probes/spec.md) |
| **006** | **零引擎源码修改的三轴硬件光栅化体素化（`r.BrickGI.HwVoxelize` + Crytek Sponza 测试场）** | `Implemented & Verified`（AC 5 / 5 全部通过；0 行引擎修改、零 GS、零 CPU 顶点拷贝；完整 UE Material Graph 逐像素贴图/AlphaTest/Substrate PBR；Sponza 活跃体素化 `-28.8%~-36.8%`，Zone 3 动态 `-31.0%~-46.0%`） | UE 5.8.4 (`ES3_1` + `SM6`) | Sponza + Test 双场景双端实测验收通过 (`v0.6.0-hw-voxelizer`) | [006-hw-3axis-voxelization/spec.md](./006-hw-3axis-voxelization/spec.md) |
| **007** | **macOS (Apple M3 Max) 与 iOS 真机 (iPhone 17 Pro Max) Metal 跨平台适配及 `≤ 2 ms` 优化实测** | `Implemented & Verified`（修复 2D 原子位图、Cooked 代理绕序、AGX `HalfRes=1` 无分支双边上采样、硬件 Additive Blend 零拷贝；真机 `1912×880` 达成 `1.51–1.62 ms`，75% 档位 `1.45 ms`） | UE 5.8.4 (`METAL_ES3_1` / `METAL_SM6` / `METAL_ES3_1_IOS`) | macOS + iPhone 17 Pro Max 真机验收通过 | [007-macos-ios-metal-verification/experiment_report.md](./007-macos-ios-metal-verification/experiment_report.md) |
| **008** | **UE 5.9.0 暗部画质对齐 Lumen、VRAM/GPU 联合优化与 SSAO 冗余验证（V6）** | `Implemented & Verified`（AC 6 / 6 全部通过；Transient 1D Direct Buffer + Legacy 贴图退役省 `6.13 MB` VRAM 至 `27.66 MB`；8-Ray 4×2 Radiosity + 紧凑 Probe DispatchIndirect 使总 GPU 降至 `0.239 ms SM6 / 0.198 ms ES31`；6-Step ScreenTrace 使 Sponza `2FR` 拱顶跃升 `50.4%` 且 0 漏光；实测关闭冗余 SSAO 再省 `0.060 ms`、PSNR `45–70 dB`） | UE 5.9.0 (`ES3_1` + `SM6`) | Sponza + Test 双场景双端 + SSAO A/B 验收通过 | [008-quality-perf-and-screentrace/spec.md](./008-quality-perf-and-screentrace/spec.md) |
| **009** | **20-bit RGBE 显存再降 4 MB、YCoCg Luma-L1SH + `2×2` 探针、`4.8m` ScreenTrace 与大场景扩展优化（V7）** | `Implemented & Verified`（AC 6 / 6 全部通过；20-bit HDR RGBE + Oct10-10 Normal 退役 `4 MB` Emissive Atlas，总常驻 VRAM 压至 `23.82 MB` `-30%`；YCoCg SH + `2×2` Bilinear 使 `Integrate` 提速 `-36.8%~-38.9%`、`FinalGather` `-11%+`；8-Step `4.8m` ScreenTrace 推升 `2FR` 拱顶至 `58.3%` 且 `0.5m` 薄墙零漏光；Static/Movable Actor & Light 缓存 + Coarse LOD 硬件体素化 + 跨 Brick 内部面剔除） | UE 5.9.0 (`ES3_1` + `SM6`) | Sponza + Test 双场景双端验收通过 | [009-vram-ycocg-2x2-and-4m8-screentrace/spec.md](./009-vram-ycocg-2x2-and-4m8-screentrace/spec.md) |
| **010** | **`8-Lane/Face` 协作 Radiosity、`R16_UINT` 映射图集（-3.75 MB）、动态光照响应与自发光软钳位（V8）** | `Implemented & Verified`（AC 5 / 5 全部通过；PC RTX 5080 `BrickRadiosity` 暴降 **-77.7% SM6 (`0.121→0.027 ms`, 4.48×) / -69.1% ES31 (`0.097→0.030 ms`, 3.23×)**，总 GI **`0.136 ms SM6 / 0.129 ms ES31`**、VRAM **`20.07 MB`**；iPhone 17 Pro Max 真机实测总 VRAM 降至 **`21.15 MB (100%) / 20.02 MB (75%)`**，重负载 `H32/I32` 动态 GI **`-10.7% / -21.0%`**） | UE 5.9.0 (`ES3_1` + `SM6`) + UE 5.8.4 (`METAL_ES3_1_IOS`) | PC 双端 + iPhone 17 Pro Max 真机验收通过 | [010-radiosity-8lane-r16mapping-and-reactivity/spec.md](./010-radiosity-8lane-r16mapping-and-reactivity/spec.md) |
| **011** | **按需动态粗糙/镜面间接反射（`r.BrickGI.SpecularGI`）、`10m` 精化 ScreenTrace 与一键分级画质预设（V9）** | `Implemented & Verified`（AC 5 / 5 全部通过；所有高画质项严格 CVar 门控，PC 默认档位 0 回归 `0.136 ms / 20.07 MB`，Mobile Tier 0 均摊跌破 **`0.090 ms`**，Ultra Tier 2 金属实时反射且哑光零噪点；iOS 已集成 `rerun_sec41_ios.py` `T0/T1/T2/H_NOST` 自动化测试设施并完成默认门控真机基线验证） | UE 5.9.0 (`ES3_1` + `SM6`) + UE 5.8.4 (`METAL_ES3_1_IOS`) | PC 全档位验收通过 + iOS 默认门控基线已测 | [011-ondemand-specular-gi-and-quality-tiers/spec.md](./011-ondemand-specular-gi-and-quality-tiers/spec.md) |
| **012** | **Probe 空间微型神经 KPCN 降噪、17D 神经方向潜向量与混合镜面反射（Spec 012 + 012.5）** | `Implemented & Verified`（17D 神经探针 + 3 个内联 FP16 MLP + Tile-Compacted Hybrid Mirror Specular；iPhone 17 Pro Max 87 轮 Medium 锁频 0 Ensure，`N16_I 0.481 ms / 17.16 MB`、`N16_I_LOWMEM 0.481 ms / 9.91 MB`、Sponza Case 4 `C4_PureNeural_75 0.909 ms` `-35.8%` vs Legacy RT、`C4_HybridMirror08_75 1.051 ms` `-25.7%`） | UE 5.9.0 (`ES3_1` + `SM6` + `METAL_ES3_1_IOS`) | Mac + iPhone 17 Pro Max 87 轮实测验收通过 | [012-neural-probe-kpcn-and-latent-encoding/spec.md](./012-neural-probe-kpcn-and-latent-encoding/spec.md) |
| **013** | **Pack 6 纯插件 P0 优化（8-Ray Folded-vMF MIS、FP16 高光合成 + Lazy Mirror、VisFace 异步页回收、7-uint 紧缩体素化与 `SpecularSkyScale`）** | `Implemented & Verified`（AC 5 / 5 全部通过；iPhone 17 Pro Max 33 轮 Medium 锁频 + 31 张实拍 0 Ensure：8-Ray 单像素尖峰 **`76.59 → 18.999` (`-75.2%`)** 正式达标；Sponza Case 4 活跃砖 **`586 → 1,120`**、`Pending: 384 → 0`、页占用 **`16,384 → ~4,034` (`-75.4%`)**，且 **`C4_HybridMirror08_75` 跌破 1 ms (`0.974 ms`, `-7.3%`)**、**`C4_PureNeural_75` 降至 `0.831 ms` (`-8.6%`)**） | UE 5.9.0 (`ES3_1` + `SM6` + `METAL_ES3_1_IOS`) | Mac 双端 + iPhone 17 Pro Max 33 轮实测验收通过 | [013-pack6-vmf-fp16-page-reclaim-and-fast-revox/spec.md](./013-pack6-vmf-fp16-page-reclaim-and-fast-revox/spec.md) |

---

## 2. 单个 Spec 目录标准结构

每个特性目录 `specs/<NNN>-<feature-name>/` 严格包含以下 6 份核心文档与 `assets/` 实证目录：

| 文件 | 角色定位 | Review 关注点 |
| :--- | :--- | :--- |
| `spec.md` | **需求与接口规格书**（Why & What） | 目标边界、非目标、显存/帧率硬指标、CVar 契约、验收标准 |
| `design.md` | **详细技术架构设计书**（How） | 数据结构、GPU 显存布局、RDG Pass 拓扑、着色器接口、防漏光算法 |
| `tasks.md` | **开发任务与进度看板**（Tracking） | M1–M8 已完成项（关联源码）+ 后续量产演进 Backlog + Review Checklist |
| `decisions.md` | **架构决策记录（ADR）** | 关键技术选型与排障决策的上下文、备选方案、最终选择与后果 |
| `research.md` | **行业调研与参考基线** | SIGGRAPH/GDC 论文、友商/竞品方案横评与开源参考代码 |
| `verification.md` | **实测验证与性能报告** | 4 场景对比截图（`./assets/`）、精确显存账单、`ProfileGPU` 数据与复现命令 |

---

## 3. 协作与 Review 流程约定

1. **状态流转**：`Draft` → `In Review` → `Approved` → `In Progress` → `Implemented & Verified` → `Archived`。
2. **代码与 Spec 同步**：凡修改核心 GPU 纹理格式、CVar 契约、渲染管线 Pass 顺序或影响显存/耗时预算的 PR，必须同步更新对应 `design.md`、`decisions.md`（追加 ADR）及 `verification.md`。
3. **任务追踪规范**：`tasks.md` 使用标准勾选框（`[x]` / `[ ]`）与任务编号（`T-001`），每项任务明确对应源码文件路径与验收结果。

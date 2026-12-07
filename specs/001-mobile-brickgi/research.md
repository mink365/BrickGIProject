# Research 001: 移动端纯动态 GI 行业调研与技术选型基线

> 本文件归纳本插件架构设计前完成的跨引擎移动端纯动态 GI 深度调研核心结论与参考来源，为 Design Review 提供选型依据。

---

## 1. 主流移动端纯动态 GI 方案横向对比

| 方案 | 代表引擎 / 团队 | 核心原理 | 硬件门槛 | 移动端典型 GPU 耗时 | 额外显存 | 薄墙防漏光 | 离屏间接光 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **SmartGI 2.0 (BrickGI)** | 腾讯 CROS & Arm (SIGGRAPH 2024) | 4 级稀疏体素 + **6 面独立可见面紧缩图集** + 两级 64-bit HDDA + 1/4 预算 Screen Probe | 无需 HWRT，ES3_1 / Vulkan / Metal | **~2.0 ms**（2023 旗舰机；关 Radiosity 0.5 ms） | **28 MB**（512×512×128 m） | ⭐⭐⭐ **极强**（6 面隔离 + HitFaceIdx） | ✅ 完整支持 |
| **HSGI Mobile** | 腾讯光子 (GDC 2023) | 2 级 Clipmap + Surfel 体素 + 3D Probe (Ambient Cube+VSM) + Lite Deferred Screen Probe | 无需 HWRT，UE Mobile ES3_1 | **3.18 ms**（iPhone 13 Pro A15，实机 60.29 FPS；移出 BasePass 省 2.68 ms） | 极省（2 级 Clipmap + 1×RGBA8 RT） | ⭐⭐ 强（VSM + Relocation + PlaneWeight） | ✅ 完整支持 |
| **《元梦之星》动态 GI** | 腾讯天美 | 屏幕空间体素化 → Voxel Trace → World Space Probe Volume → PS 采样 | 无需 HWRT | **< 2.0 ms** | 极低 | ⭐ 中（Probe 粒度粗，易漏光） | ⚠️ 弱（仅屏幕空间体素化） |
| **UE5 Mobile Lumen (HQ)** | Epic Games (UE 5.3–5.7) | Surface Cache + Mesh/Global SDF 或 HWRT + Screen Probe Gather | Android Desktop Renderer + Vulkan SM5（无 iOS） | **10 – 20+ ms**（30 FPS 档） | **80 – 300+ MB** | ⭐⭐⭐ 强 | ✅ 完整支持 |
| **UE 5.8 Lumen Lite** | Epic Games (UE 5.8) | 世界空间 3D Irradiance Field Gather (Clipmap) + Probe Occlusion | 主攻 Switch 2 / 掌机；手机仍受限于 Desktop Renderer | 约 HQ Lumen 1/2（省 3–5 ms） | 中~高（仍需底层 Surface Cache/SDF） | ⭐ 中（窄室内易漏光） | ✅ 完整支持 |
| **Unity 6 SCGI (Surfel)** | Unity URP (6.4–6.7 LTS) | 5D 级联 Patches + Unified Ray Tracing（Inline RT / Compute BVH 回退） | URP + Vulkan/Metal（需关 Static Batching） | 硬件 RT 路径快；Compute 回退重（中端腰斩） | 高（额外保留 Mesh & 颜色副本） | ⭐⭐ 强 | ✅ 完整支持 |
| **SSILVB / HBIL** | 跨引擎社区 | 屏幕空间地平线积分 + 32-bit Visibility Bitmask（含厚度估计） | 常规 ES3_1 / Vulkan / Metal | **1.5 – 4.0 ms**（半分辨率） | **5 – 15 MB** | ⭐⭐ 强 | ❌ 丢失屏幕外反弹 |
| **Godot 4 SDFGI** | Godot 4 | 4–8 级联 $128^3$ SDF + $17^3$ Probe（仅静态几何反弹） | 仅 Forward+，Mobile 渲染器不支持 | 强切 Forward+ 易 > 16–33 ms | **60 – 200 MB** | ⭐⭐ 中~强 | ✅ 支持（仅静态几何） |

---

## 2. 本实现吸收的关键行业优化点

1. **SIGGRAPH 2024 SmartGI 2.0 (BrickGI)**：
   - 四级稀疏空间架构（`0.5m` Voxel → `1m` VoxelGroup → `4m` Brick → `16m` BrickGroup）与 `28 MB` 9 纹理布局；
   - 6 朝向面独立光照解决薄墙漏光、`BrickFixHoles` 3×3 同平面补洞 + 同体素兜底、VisFaceCompact `8×8` 页紧缩；
   - `2×2` 虚拟 Screen Probe 1/4 帧分摊追踪 + 历史向当前帧重投影 + Screen Probe Mipmap 空洞兜底；
   - `r.BrickGI.Radiosity 0/1` 高低档画质/耗时弹性开关。
2. **iOS Xcode Metal Shader Profiler 实测避坑**：
   - `IntegrateScreenProbesCS` 中严禁对 `ScreenProbeTileSize` 做整数除法（移动 GPU 软模拟可占 **9.95%** ALU），统一改用位移与倒数乘；
   - 裁剪移动端高带宽 Rough Specular History 采样，优先保障 Diffuse GI 稳态帧率。
3. **REAC 2025 *Overwatch 2* 移动端/低端优化**：
   - Indirect Diffuse 与体素光照全面采用 `PF_FloatR11G11B10`（32-bit/px 替代 `RGBA16F` 64-bit/px），直接腰斩读写带宽与显存占用。
4. **开源算法参考**：
   - **AMD FidelityFX Brixelizer GI**：稀疏 Brick 分配器与 Screen Probe 融合思路；
   - **VoxelRT (`Tree64` / `XBrickMap`)**：64-bit 位掩码层级跳跃数据结构；
   - **OpenVDB / NanoVDB `HDDA.h`**：参数化多级 DDA 步进算法，避免边界卡死与浮点累计漂移。

---

## 3. 参考资料链接

- SIGGRAPH 2024 *Moving Mobile Graphics* — **SmartGI / BrickGI: Real-Time Dynamic Global Illumination on Mobile** (Tencent CROS & Arm)
- GDC 2023 — **HSGI: Real-Time Dynamic Global Illumination on Mobile at 60 FPS** (Tencent Lightspeed Studios)
- GDOC 2022 — **《黎明觉醒》PIP（Progressive Irradiance Probe）全机型动态 GI 实践**
- REAC 2025 — **Overwatch 2 Real-Time GI & Low-End / Mobile Optimizations**
- AMD GPUOpen — **FidelityFX Brixelizer & Brixelizer GI** (`https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK`)
- OpenVDB / NanoVDB — **`HDDA.h` Hierarchical Digital Differential Analyzer** (`https://github.com/AcademySoftwareFoundation/openvdb`)
- VoxelRT (`Tree64` / `XBrickMap`) — 64-bit Sparse Voxel Ray Traversal Reference
- 移动端纯动态 GI 完整调研原稿（Notion 归档）：`https://app.notion.com/p/42c02e2b864581a18b7cc699e87a348b?pvs=204`

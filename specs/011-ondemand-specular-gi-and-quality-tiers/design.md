# Spec 011 详细技术架构设计（How）

> **核心变更文件**：
> - 新建 Shader：`Shaders/Private/BrickGISpecular.usf`（`TraceBrickGISpecularCS`）
> - 修改 Shader：`Shaders/Private/BrickGIScreenProbe.usf`（`ScreenTraceQuality` + `BRICKGI_SPECULAR_GI` 零额外 Pass 合成）
> - 修改 C++：`BrickGITypes.h`, `BrickGISubsystem.h/.cpp`, `BrickGIShaders.h/.cpp`, `BrickGIViewExtension.h/.cpp`

---

## 1. 按需动态镜面 GI（`r.BrickGI.SpecularGI`）

### 1.1 独立 Half-Res 追踪与时域降噪（`BrickGISpecular.usf`）
仅当 `r.BrickGI.SpecularGI != 0 && DebugView == 0` 时分配 `640×360 PF_FloatR11G11B10`（`0.879 MB`）并派发 `TraceBrickGISpecularCS`（关闭时 **0 贴图分配、0 Pass 派发**）：
1. **粗糙度早退**：读取 `GBufferB.b`，凡 `Roughness > SpecularMaxRoughness`（默认 `0.45`）直接跳过追踪（在纯哑光场景实测耗时仅 `0.000 ms`！）。
2. **截断 GGX 重要采样（1 spp）**：`Xi.y * 0.70` 截断长尾防地平线穿插与噪点，利用时空 R2 序列旋转。
3. **两级混合追踪（SSR + VoxelRT HDDA + Roughness-Mip SkyLight）**：
   - 先执行 `8` 或 `12` 步二次 ScreenTrace（厚度严限 `<= 28 cm`，保证 `0.5m` 薄墙零穿透；支持 Mobile TBDR `HasScreenTrace == 2u` `PrevSceneColor` 重投影）；
   - 屏幕未命中立即回退 `32` 步 VoxelRT HDDA 采样 `BrickVisFacesLighting`，消除传统 SSR 屏幕边缘/背面变黑；
   - 逃逸天空时按 `lerp(0.0, SkyLightCubemapMip, Roughness)` 采样天空 Cubemap，镜面金属获得锐利天空倒影。
4. **粗糙度引导 `3×3` LDS 预滤波 + 复用深度历史的时域降噪**：
   - 利用同线程组 `GsCurSpec[8][8]` 对粗糙度在 `0.15..0.45` 的像素做平滑预滤波（消除 1-spp GGX 闪烁，同时保持 `Roughness < 0.05` 镜面锐利）；
   - 直接复用 `PrevIndirectHistoryDepthTex`（**0 额外深度缓冲**）做 3×3 方差钳位时域累积。

### 1.2 零额外 Pass PBR EnvBRDF 合成（`BrickGICompositePS`）
- 新增静态编译排列 `FUseSpecularGIDim`（`BRICKGI_SPECULAR_GI`）：默认关闭时完全不编入着色器，保证零 ALU / 寄存器开销。
- 开启时：
  - 漫反射按金属度能量守恒：`DiffuseColor = BaseColor * (1.0 - Metallic)`；
  - 镜面使用 Karis 2014 6 指令移动端精确 `BrickGIEnvBRDFApprox(F0, Roughness, NoV)` + 光滑过渡 `RoughFade` + 非金属掠射微遮蔽 `GrazingAO = lerp(saturate(NoV * 2.5 + 0.15), 1.0, Metallic)`（杜绝粗糙砖墙掠射泛白/湿面感）；
  - 直接累加到已有硬件 `Additive Blend` 输出，**零额外 RenderPass、零 SceneColor 拷贝**。

---

## 2. 按需 `10m` 精化 ScreenTrace（`r.BrickGI.ScreenTraceQuality`）
在 `TraceScreenProbesHDDACS` 中以 Wave 统一标量 `ScreenTraceQuality` 分流：
- `0`（默认）：保持 V8 完全相同的 `[unroll]` 8-step `4.8m` 极速路径；
- `1`（按需高配）：16-step 二次步进覆盖 `0.1m .. 10.0m` + 命中区间 `2-step` 二分深度精化，厚度上限仍严格锁死 `<= 30 cm`（0 穿墙漏光）。

---

## 3. 一键三档画质预设（`r.BrickGI.QualityTier`）

| 档位 | 目标平台 | 自动应用的 CVar 组合 |
| :---: | :--- | :--- |
| **`-1`**（默认） | 手动精调 | 保持各独立 CVar 不变 |
| **`0`** | Mobile Low / Mid 60 FPS | `HalfProbeRays=1 (32 rays), RadiosityRays=4, LightingUpdateInterval=2, ScreenTraceQuality=0, SpecularGI=0` |
| **`1`** | Mobile High / Flagship | `HalfProbeRays=0 (64 rays), RadiosityRays=8, LightingUpdateInterval=1, ScreenTraceQuality=0, SpecularGI=0` |
| **`2`** | PC / Ultra | `HalfProbeRays=0, RadiosityRays=8, LightingUpdateInterval=1, ScreenTraceQuality=1 (10m), SpecularGI=1` |

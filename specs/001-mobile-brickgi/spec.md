# Spec 001: UE 5.8.4 `MobileBrickGI` 移动端纯动态全局光照插件

| 元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `001-mobile-brickgi` |
| **Status** | `Implemented & Verified`（Ready for Design Review） |
| **Version** | `v1.0.0` |
| **Target Engine** | Unreal Engine **5.8.4** (`F:\DCProject\DCEngine`) |
| **Host Project** | `BrickGIProject` (`../../BrickGIProject.uproject`) |
| **Plugin Path** | `Plugins/MobileBrickGI/` (`../../Plugins/MobileBrickGI/MobileBrickGI.uplugin`) |
| **Last Updated** | `2026-12-07` |

---

## 1. 背景与目标（Goals）

移动端（Android / iOS）受限于 TBDR 带宽墙、统一内存（UMA）容量约束与 4–6 W 温控功耗墙，桌面级动态 GI（如 UE5 HQ Lumen、VXGI、Godot SDFGI）难以在 60 FPS 档位直接落地。

本 Spec 旨在基于 **SIGGRAPH 2024 *SmartGI / BrickGI*** 架构，融合 **AMD FidelityFX Brixelizer GI**、**VoxelRT**、**NanoVDB HDDA** 及 **OW2 / iOS Metal Profiler** 移动端微优化，在 UE 5.8.4 中落地一套**独立、零引擎源码入侵的移动端纯动态漫反射 GI 插件（`MobileBrickGI`）**，达成以下目标：

1. **零引擎源码修改**：纯 UE Plugin 形态，不修改 `F:\DCProject\DCEngine` 任何引擎文件，支持直接迁移至其他 UE 5.8 工程。
2. **双渲染路径原生兼容**：同时通过 `ISceneViewExtension` 挂载 **Mobile Deferred / Forward（`PrePostProcessPassMobile_RenderThread` / `PCD3D_ES3_1`）** 与 **Desktop Deferred（`PrePostProcessPass_RenderThread` / `PCD3D_SM5`/`SM6`）**。
3. **严格对齐 28 MB 核心显存预算**：覆盖 `512 × 512 × 128 m` 世界空间，核心 9 张 GPU 纹理总计控制在 `28.09 MB` 以内。
4. **强防漏光能力**：支持 `0.5 m`（单体素厚度）薄墙室内外光隔离，不依赖硬件光线追踪（RT Core）。
5. **纯动态响应**：无需离线烘焙，实时响应动态光源、动态物体移动（增量重体素化）与相机跨区域移动（Brick Reprojection）。
6. **自动化视觉与性能回归基线**：提供 4 场景程序化测试关卡与一键 CLI 基准采样，输出多视角对比图、显存账单与 `ProfileGPU` 逐 Pass 耗时。

---

## 2. 非目标（Non-Goals / Out of Scope in v1.0）

- **不包含镜面反射（Specular GI / Glossy Reflections）**：v1.0 专注漫反射间接光照（Diffuse GI），镜面反射交由 SSR / Reflection Capture 承担。
- **不包含 SkeletalMesh / Landscape / Foliage InstancedMesh 的精细体素化**：v1.0 覆盖 `UStaticMeshComponent`（含 Static 与 Movable），骨骼网格、地形与植被列为 v1.1+ Backlog（见 [tasks.md](./tasks.md)）。
- **不包含离线 Brick 烘焙磁盘缓存与材质贴图 UV 采样**：v1.0 提取材质 `BaseColor`/`Color`/`EmissiveColor` 参数；贴图反照率烘焙与磁盘流式缓存列为后续迭代。
- **不包含 Android / iOS 真机 APK/IPA 打包**：v1.0 在 Windows UE 5.8.4 上完成 `PCD3D_ES3_1`（Mobile Deferred Preview）与 `PCD3D_SM6` 实测，真机 Vulkan/Metal 实测列为 M9 任务。

---

## 3. 硬性技术约束（Constraints）

| 约束维度 | 指标要求 | 验证方式 |
| :--- | :--- | :--- |
| **引擎入侵度** | `0` 行引擎源码改动 | `F:\DCProject\DCEngine` 无任何新增/修改文件 |
| **着色器兼容性** | 全 19 个 Global Shader 必须通过 `PCD3D_ES3_1` 与 `PCD3D_SM6` 编译，**零 Typed UAV Load**、**零 Geometry Shader 依赖** | UE 5.8.4 启动全量全局着色器编译退出码 `0` |
| **核心体素池显存** | 核心 9 纹理总显存 `≤ 28.5 MB` | `BrickGI.DumpStats` 日志实测 |
| **薄墙防漏光** | `50 cm`（1 Voxel）隔墙外侧直照强光，内侧暗室无阳光/色溢穿透 | Zone 2 对比截图人工核验 |
| **稳态帧耗时（桌面预览参考）** | `1280×720` 下 `FinalGather` `< 0.5 ms`（RTX 5080），结构工作量满足移动旗舰 `< 1.5–2.5 ms` 推算预算 | `ProfileGPU` 日志逐 Pass 核验 |

---

## 4. 控制台变量（CVars）与调试接口契约

| CVar / 命令 | 类型 | 默认值 | 语义与运行期影响 |
| :--- | :--- | :--- | :--- |
| `r.BrickGI.Enable` | `int` | `1` | `0`=完全跳过渲染与体素更新；`1`=开启 |
| `r.BrickGI.Radiosity` | `int` | `1` | `0`=单次弹射（跳过 `BrickRadiosityCS`，省 ~60% 光照耗时）；`1`=多弹射乒乓累加 |
| `r.BrickGI.RadiosityRays` | `int` | `8` | 多弹射每可见面余弦半球 HDDA 光线数（范围 `4..32`） |
| `r.BrickGI.QuarterRate` | `int` | `1` | `1`=`2×2` 虚拟探针组每帧仅追踪 1/4（配合 History 重投影）；`0`=全速率追踪 |
| `r.BrickGI.DebugView` | `int` | `0` | `0`=最终合成，`1`=纯间接辐照度，`2`=6面体素光照缓存，`3`=Screen Probe 8×8 Atlas，`4`=纯直接光（关GI对照），`5`=体素法线 |
| `r.BrickGI.MaxBricksPerFrame` | `int` | `15` | 每帧增量体素化最大 Brick 数（防移镜/加载尖峰） |
| `r.BrickGI.MaxLightingBricksPerFrame` | `int` | `24` | 每帧光照注入轮转 Brick 数 |
| `r.BrickGI.VoxelSizeCm` | `float` | `50.0` | 体素边长（cm），默认 `50 cm = 0.5 m` |
| `r.BrickGI.IndirectIntensity` | `float` | `1.0` | 间接漫反射强度缩放系数 |
| `r.BrickGI.SkyIntensity` | `float` | `0.35` | 逃逸至天空的 HDDA 射线天光增益 |
| `r.BrickGI.TemporalAlpha` | `float` | `0.15` | 屏幕空间时域降噪混合因子（越小越稳，越大动态响应越快） |
| `BrickGI.DumpStats` | ConsoleCmd | — | 向日志输出 9 纹理精确字节数、Screen Probe 显存、活跃 Brick/Page 数与 CVar 状态 |

---

## 5. 验收标准（Acceptance Criteria）

- [x] **AC-1 编译与双端兼容**：UE 5.8.4 `UnrealBuildTool` 零错误零警告构建 `BrickGIProjectEditor` + `MobileBrickGI`；19 个着色器在 `PCD3D_ES3_1` 与 `PCD3D_SM6` 均编译通过。
- [x] **AC-2 溢色与多弹射（Zone 1 Cornell）**：纯直接光死黑的背墙与顶面被间接光平滑照亮，左右红/绿墙产生清晰色溢；开启 `Radiosity` 相对关闭产生可见二次弹射提亮。
- [x] **AC-3 薄墙防漏光（Zone 2 ThinWall）**：`50 cm` 单体素薄墙室外受强太阳光 + 橙色反射板直照，室内暗室零穿透漏光。
- [x] **AC-4 动态几何增量更新（Zone 3 Dynamic）**：可移动墙体/遮挡体位移后，自动触发脏 Brick 重体素化并更新间接光与阴影。
- [x] **AC-5 复杂遮挡与转角保边（Zone 4 Corridor）**：多柱廊暗区被柔和照亮，柱缘在 `PLANE_WEIGHTING + Normal^6` 约束下锐利无渗色。
- [x] **AC-6 显存与性能量化归档**：输出完整 `BrickGI.DumpStats` 与 4 档位 `ProfileGPU` 实测表（见 [verification.md](./verification.md)）。

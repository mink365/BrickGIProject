# Tasks 001: `MobileBrickGI` 开发进度与演进路线看板

| 元数据 | 内容 |
| :--- | :--- |
| **对应 Spec** | [spec.md](./spec.md) · [design.md](./design.md) |
| **当前阶段** | **v1.0 MVP 全部完成（8/8 里程碑通过实测）**，进入 Design Review 与 v1.1 量产化规划 |
| **最后更新** | `2026-12-07` |

---

## 1. v1.0 已完成里程碑（M1 – M8）

### M1: UE 5.8.4 宿主工程与插件骨架
- [x] **T-001** 创建宿主工程 `BrickGIProject.uproject`（关联 `F:/DCProject/DCEngine`）、`Target.cs` 与 Mobile Deferred `DefaultEngine.ini`（`r.Mobile.ShadingPath=1`, `r.DynamicGlobalIlluminationMethod=0`, `PCD3D_ES31` + `PCD3D_SM5`/`SM6`）。
  - 产出：[BrickGIProject.uproject](../../BrickGIProject.uproject)、[DefaultEngine.ini](../../Config/DefaultEngine.ini)
- [x] **T-002** 创建 `MobileBrickGI.uplugin`（`LoadingPhase: PostConfigInit`）、`MobileBrickGI.Build.cs`、模块启动着色器目录映射 `/Plugin/MobileBrickGI`。
  - 产出：[MobileBrickGI.uplugin](../../Plugins/MobileBrickGI/MobileBrickGI.uplugin)、[MobileBrickGI.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/MobileBrickGI.cpp)

### M2: CPU 稀疏砖/页分配与场景管理子系统
- [x] **T-003** 实现核心常量、16-byte 对齐 GPU 结构体与 11 个运行期 CVar。
  - 产出：[BrickGITypes.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGITypes.h)
- [x] **T-004** 实现 `FBrickAllocator`（4,096 槽位）与 `FBrickVisFacesAllocator`（16,384 个 `8×8` 页）。
  - 产出：[BrickGIAllocator.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGIAllocator.h)
- [x] **T-005** 实现 `UBrickGISubsystem`（静/动态 `UStaticMeshComponent` 追踪、LOD0 三角缓存 + 12 三角形 AABB 兜底、材质颜色提取、视锥+距离限流 `k=15`、Brick Reprojection、物理光单位换算）。
  - 产出：[BrickGISubsystem.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGISubsystem.cpp)

### M3: Bricklizer GPU 体素化与 8×8 页紧缩管线
- [x] **T-006** 实现 `BrickGICommon.ush`（32-bit Mapping 编解码、`uint2` 64-bit 位掩码、八面体法线、采样工具）。
  - 产出：[BrickGICommon.ush](../../Plugins/MobileBrickGI/Shaders/Private/BrickGICommon.ush)
- [x] **T-007** 实现保守 Tri-AABB 6 面体素化（`HalfExtent = 0.505`）、空洞修补、无竞争页紧缩与 MapBox 平移重投影着色器。
  - 产出：[BrickVoxelize.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickVoxelize.usf)、[BrickFixHoles.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickFixHoles.usf)、[BrickVisFaceCompact.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickVisFaceCompact.usf)、[BrickReprojection.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickReprojection.usf)

### M4: 两级 64-bit HDDA 光追与直接/多弹射光照注入
- [x] **T-008** 实现参数化 3 级跳跃 HDDA 光追库（精确返回 `HitFaceIdx`）。
  - 产出：[BrickGIHDDA.ush](../../Plugins/MobileBrickGI/Shaders/Private/BrickGIHDDA.ush)
- [x] **T-009** 实现有效可见面 Indirect Dispatch 紧缩、多光源 HDDA 阴影直照与可开关乒乓多弹射 Radiosity。
  - 产出：[BrickDirectLighting.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickDirectLighting.usf)、[BrickRadiosity.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickRadiosity.usf)

### M5: Screen Probe Final Gather 与双路径 RDG Hook
- [x] **T-010** 实现 8 个 Screen Probe & Composite 着色器（1/4 虚拟组、零 Typed UAV Load 重投影、64 射线 SharedMem 归约、Mipmap 兜底、3×3 `PLANE_WEIGHTING + Normal^6` 滤波、3×3 Clamp 时域降噪、HDR PS 合成 + 6 种 DebugView）。
  - 产出：[BrickGIScreenProbe.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickGIScreenProbe.usf)
- [x] **T-011** 实现 19 个 `FGlobalShader` 绑定、`FBrickGIViewExtension` 双管线 Hook（Mobile + Desktop）、精准 Mobile 法线模式判别与 `BrickGI.DumpStats` 命令。
  - 产出：[BrickGIShaders.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIShaders.h)、[BrickGIViewExtension.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIViewExtension.cpp)

### M6: 编译与全量着色器验证
- [x] **T-012** 通过 UE 5.8.4 `UnrealBuildTool` 实现 `BrickGIProjectEditor` + `MobileBrickGI` 0 错误 0 警告编译链接。
- [x] **T-013** 验证全 19 个全局着色器在 `PCD3D_ES3_1` 与 `PCD3D_SM6` 均 0 错误通过编译与 RDG 校验。

### M7 – M8: 4 场景自动化测试与视觉/性能基准归档
- [x] **T-014** 实现 `ABrickGITestHarness` + `ABrickGITestGameMode`（Cornell 色溢、0.5m 薄墙防漏光、动态移动物体、多柱廊）并自动驱动截屏与 4 档位 `ProfileGPU`。
  - 产出：[BrickGITestHarness.cpp](../../Source/BrickGIProject/BrickGITestHarness.cpp)、[BrickGITestGameMode.cpp](../../Source/BrickGIProject/BrickGITestGameMode.cpp)
- [x] **T-015** 完成双路径（ES3_1 & SM6）实拍图人工核验、问题闭环（ADR-004~008）与性能报告归档。
  - 产出：[verification.md](./verification.md)

---

## 2. Design Review Checklist（待评审勾选）

- [ ] **DR-01 显存预算评审**：确认核心 9 纹理 `28.094 MB` + 辅助 `VisFacesDirectAtlas 4 MB` + Screen Probe `11.522 MB`（720p）是否符合目标项目移动端 LMK 预算；评估是否通过合并 Direct/Lighting 缓冲或半分辨率 `IndirectDiffuse` 进一步压缩 `~10 MB`。
- [ ] **DR-02 CPU 几何上传开销评审**：当前 `UBrickGISubsystem` 在 GameThread 逐帧扫描 `TrackedPrimitives` 并构建脏砖三角形数组；评估大世界数千 Actor 场景下是否迁移至 `FPrimitiveSceneProxy` / 空间四叉树索引或异步 TaskGraph。
- [ ] **DR-03 材质反照率提取策略评审**：评估是否需要支持纹理贴图（`UTexture2D`）平均色烘焙或离线预计算 Mesh Card 颜色。
- [ ] **DR-04 移动端真机档位策略评审**：确定高中低端机型对应的 `r.BrickGI.Radiosity`、`r.BrickGI.QuarterRate` 与 `IndirectDiffuse` 分辨率缩放（全分 vs 半分）预设。

---

## 3. 后续迭代 Backlog（v1.1+ Roadmap）

### M9: 移动端真机性能与带宽极致优化（High Priority）
- [ ] **T-101 半分辨率 `IntegrateScreenProbes` + 双边上采样**：将全屏 720p/1080p `IntegrateScreenProbes` + `TemporalDenoise` 降至半分辨率（`1/4` 像素量），预计削减移动 GPU 50%+ 带宽与 ~6 MB 瞬态显存。
- [ ] **T-102 合并 `VisFacesDirect` 与乒乓缓存**：复用瞬态 RDG 缓冲或单帧原地更新策略，将额外 `4 MB` `VisFacesDirectAtlas` 压至 `0 MB`（常驻总显存严格锁定 `28.094 MB`）。
- [ ] **T-103 真机 Android Vulkan / iOS Metal 实机采集**：打包至 Snapdragon 8 Gen 3 / Dimensity 9300 / iPhone 15 Pro，使用 Snapdragon Profiler / Xcode Metal System Trace 获取 15 分钟温控稳态逐 Pass 耗时。

### M10: 场景资产与几何覆盖扩展（Medium Priority）
- [x] **T-104 导出可视化 `.umap` 测试关卡**：已通过 [generate_brickgi_test_map.py](../../Scripts/generate_brickgi_test_map.py) 固化生成 `/Game/Maps/L_BrickGI_Test.umap` 与 `/Game/Materials/MI_BrickGI_*.uasset`，含全部 4 测试区、光源、`PlayerStart` 与 4 个命名机位，并设为 `EditorStartupMap` / `GameDefaultMap`。
- [ ] **T-105 支持 Landscape 地形、ISM/HISM 植被与贴图反照率**：接入 `UInstancedStaticMeshComponent` 与贴图主色采样（或 Runtime Virtual Texture / Mesh Card 采样）。
- [ ] **T-106 空间加速结构优化 CPU 脏砖查询**：为 `UBrickGISubsystem` 增加 3D Uniform Grid / BVH 索引并将三角形收集迁入后台 `UE::Tasks`，确保千级 Actor 场景 GameThread `< 0.3 ms`。

### M11: 大世界流式与画质增强（Low Priority）
- [ ] **T-107 离线预烘焙静态 Brick 缓存流式加载**：静态区域离线预生成 Brick 数据，运行时仅对动态物体执行增量 Bricklizer。
- [ ] **T-108 Vulkan Inline Ray Query (`VK_KHR_ray_query`) 旗舰增强档**：在支持 HWRT 的移动旗舰机上提供硬件光追补充精细遮挡。

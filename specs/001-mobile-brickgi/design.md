# Design 001: `MobileBrickGI` 详细技术架构设计

| 元数据 | 内容 |
| :--- | :--- |
| **对应 Spec** | [spec.md](./spec.md) |
| **状态** | `Implemented & Verified` |
| **关联源码根目录** | [Plugins/MobileBrickGI/](../../Plugins/MobileBrickGI/) |

---

## 1. 架构总览与端到端数据流

`MobileBrickGI` 采用 **CPU 稀疏砖/页管理 + GPU 全 Compute 体素化压缩 + 两级 64-bit HDDA 光追 + 1/4 预算 Screen Probe Final Gather** 的四阶段流水线，完整挂载在 UE 5.8.4 RDG 之上。

```mermaid
flowchart LR
    subgraph CPU["CPU 调度层 (UBrickGISubsystem)"]
        A1["静态/动态 StaticMesh 追踪<br/>LOD0 三角形缓存 + 材质颜色提取"]
        A2["BrickAllocator (4096)<br/>VisFacesAllocator (16384 Pages)"]
        A3["视锥+距离优先级限流 (k=15)<br/>MapBox 越界 Brick Reprojection"]
        A1 --> A2 --> A3
    end

    subgraph S1["Stage 1: Bricklizer (GPU Compute)"]
        B1["BrickReprojectionCS<br/>(相机越界平移复用)"]
        B2["BrickClearCS<br/>(回收脏/出界砖)"]
        B3["BrickVoxelizeTrianglesCS<br/>(保守 Tri-AABB -> 6 独立面)"]
        B4["BrickFixHolesCS<br/>(内部剔除 + 3x3 邻域/自身补洞)"]
        B5["BrickVisFaceCompactCS<br/>(无竞争 InterlockedAdd 8x8 页紧缩)"]
        B1 --> B2 --> B3 --> B4 --> B5
    end

    subgraph S2["Stage 2: Lighting Injection"]
        C1["BrickCompactLightingFacesCS<br/>+ BuildIndirectArgsCS"]
        C2["BrickDirectLightingCS<br/>(多光源 + 2-Level HDDA ShadowRay)"]
        C3["BrickRadiosityCS (可开关)<br/>(N 条半球 HDDA 读上帧乒乓缓存)"]
        C1 --> C2 --> C3
    end

    subgraph S3["Stage 3: Screen Probe Final Gather"]
        D1["GenerateScreenProbesCS<br/>(16x16 Tile, 2x2 组 1/4 激活)"]
        D2["ReprojectScreenProbesCS<br/>(History->Current, 零 Typed UAV Load)"]
        D3["TraceScreenProbesHDDACS<br/>(8x8=64 射线 + SharedMem 归约)"]
        D4["BuildScreenProbeMipmapCS<br/>(2x2 空洞兜底)"]
        D5["IntegrateScreenProbesCS<br/>(3x3 PLANE_WEIGHTING -> RG11B10F)"]
        D6["TemporalDenoiseCS<br/>(深度校验 + 3x3 邻域 Clamp)"]
        D7["BrickGICompositeVS/PS<br/>(合入 HDR SceneTextures.Color.Resolve)"]
        D1 --> D2 --> D3 --> D4 --> D5 --> D6 --> D7
    end

    CPU -->|"FBrickGIFrameUpload"| S1
    S1 -->|"9 核心纹理池 (28.094 MB)"| S2
    S2 -->|"VisFacesLightingAtlas"| S3
```

---

## 2. 四级稀疏空间层级与 9 纹理精确显存契约

### 2.1 四级层级（UE 坐标 `1 m = 100 cm`）

| 层级 | 维度 | 物理尺寸 | 加速位图映射 |
| :--- | :--- | :--- | :--- |
| **L0: Voxel** | `1 × 1 × 1` | `50 × 50 × 50 cm` (`0.5 m`) | 6 独立方向面（`+X, -X, +Y, -Y, +Z, -Z`） |
| **L1: VoxelGroup** | `2 × 2 × 2` Voxels | `1 × 1 × 1 m` | `BrickBitMask` 中的 1 bit |
| **L2: Brick** | `8 × 8 × 8` Voxels = `4³` VoxelGroups | `4 × 4 × 4 m` | **64-bit `BrickBitMask`**（`2 × uint32`） |
| **L3: BrickGroup** | `4 × 4 × 4` Bricks | `16 × 16 × 16 m` | **64-bit `BrickGroupBitMask`**（`2 × uint32`） |
| **World MapBox** | `32 × 32 × 8` BrickGroups = `128 × 128 × 32` Bricks | **`512 × 512 × 128 m`** | 相机越界按 BrickGroup 对齐平移重投影 |

### 2.2 32-bit `BrickMappingAtlas` 位域布局

定义见 [BrickGICommon.ush](../../Plugins/MobileBrickGI/Shaders/Private/BrickGICommon.ush)：
```text
Bit [31 .. 19] : XBias   (13-bit, 范围 0..8191, 指向 1024x1024 VisFacesAtlas 起点 X)
Bit [18 ..  6] : YBias   (13-bit, 范围 0..8191, 指向 1024x1024 VisFacesAtlas 起点 Y)
Bit [ 5 ..  0] : FaceBit ( 6-bit, bit f 表示第 f 个朝向面是否为有效可见面)
```
单个体素的 `1..6` 个有效可见面强制连续分配在同一个 `8×8` 页内，因此任意命中朝向面 `FaceIdx` 的纹素坐标可通过 `countbits(FaceBit & ((1u << FaceIdx) - 1u))` **零循环 O(1) 解包**。

### 2.3 GPU 常驻资源精确清单

| 纹理名 | 维度 | 像素格式 | 理论/实测显存 | 类别 |
| :--- | :--- | :--- | ---: | :--- |
| `BrickGroupBitMask` | `32×64×8` | `PF_R32_UINT` | `0.062 MB` | 核心 9 纹理 |
| `BrickTexture` | `128×128×32` | `PF_R16G16_UINT` | `2.000 MB` | 核心 9 纹理 |
| `BrickBitMask` | `64×128` | `PF_R32_UINT` | `0.031 MB` | 核心 9 纹理 |
| `BrickOpacityAtlas` | `512×512×8` | `PF_G8` | `2.000 MB` | 核心 9 纹理 |
| `BrickMappingAtlas` | `512×512×8` | `PF_R32_UINT` | `8.000 MB` | 核心 9 纹理 |
| `VisFacesAlbedoAtlas` | `1024×1024` | `PF_R32_UINT` | `4.000 MB` | 核心 9 纹理 |
| `VisFacesNormalAtlas` | `1024×1024` | `PF_R32_UINT` | `4.000 MB` | 核心 9 纹理 |
| `VisFacesLightingAtlas` | `1024×1024` | `PF_FloatR11G11B10` | `4.000 MB` | 核心 9 纹理 |
| `VisFacesEmissiveAtlas` | `1024×1024` | `PF_FloatR11G11B10` | `4.000 MB` | 核心 9 纹理 |
| **核心 9 纹理合计** | — | — | **`28.094 MB`** | 对齐论文 28 MB |
| `VisFacesDirectAtlas` | `1024×1024` | `PF_FloatR11G11B10` | `4.000 MB` | 直接光/乒乓分离辅助 |
| Screen Probe & History（720p） | `80×45` / `640×360` / `1280×720` | `RGBA32F`/`RGBA16F`/`R11G11B10F` | `11.522 MB` | 视口相关瞬态/历史 |

---

## 3. 核心模块与源码映射

### 3.1 CPU 调度子系统
- **[BrickGITypes.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGITypes.h)**：全局常量（`PagesPerBrick = 12`、网格维度）、16-byte 对齐 GPU 结构体（`FBrickGITriangleGPU` 64B、`FBrickGIDispatchBrickGPU`、`FBrickGILightGPU`）、11 个 CVar 声明。
- **[BrickGIAllocator.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGIAllocator.h)**：`FBrickAllocator`（管理 `64×64 = 4,096` 活跃砖槽位）与 `FBrickVisFacesAllocator`（管理 `128×128 = 16,384` 个 `8×8` 页）。
- **[BrickGISubsystem.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGISubsystem.h) / [.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGISubsystem.cpp)**：
  - 继承 `UTickableWorldSubsystem`，自动扫描场景内 `UStaticMeshComponent`；
  - 缓存网格 LOD0 局部三角形，针对无 CPU 索引访问权限的 Cooked Mesh 提供 **12 三角形局部 AABB 代理兜底**；
  - 检测 Movable 物体位移并标记新旧覆盖 Brick 为脏，按视锥夹角 + 距离排序每帧限流上传 `k ≤ 15` 砖；
  - 收集 `DirectionalLight` / `SpotLight` / `PointLight` / `SkyLight`，按 `ELightUnits`（`Candelas`/`Lumens`/`Unitless`）物理换算亮度，提交 `FBrickGIFrameUpload` 至渲染线程。

### 3.2 GPU RDG 管线与双端 Hook
- **[BrickGIViewExtension.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Public/BrickGIViewExtension.h) / [.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIViewExtension.cpp)**：
  - 挂接 `PrePostProcessPassMobile_RenderThread`（UE Mobile Deferred/Forward）与 `PrePostProcessPass_RenderThread`（Desktop Deferred）；
  - 精确判别 Mobile Deferred 法线编码：`MobileUsesExtendedGBuffer(ShaderPlatform) && !IsStaticLightingAllowed()` → Mode 1（RGB 线性法线），否则 Mode 2（八面体 RG），无 GBufferA 回退 Mode 0（深度导数重建）；
  - 通过 `AcquirePoolTextures()` 处理首帧创建清零 + 帧末 `QueueTextureExtraction`，后续帧 `RegisterExternalTexture`；
  - `BrickGIComposite` 使用全屏单三角形 Pixel Shader 写入 **`SceneTextures.Color.Resolve`**（Tonemapper 之前），不要求 SceneColor 具备 UAV 权限。
- **[BrickGIShaders.h](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIShaders.h) / [.cpp](../../Plugins/MobileBrickGI/Source/MobileBrickGI/Private/BrickGIShaders.cpp)**：注册全部 19 个 `FGlobalShader`。

### 3.3 19 个 HLSL 着色器清单

| 着色器文件 | 入口函数（Entry Points） | 核心技术细节 |
| :--- | :--- | :--- |
| [BrickGICommon.ush](../../Plugins/MobileBrickGI/Shaders/Private/BrickGICommon.ush) | 公共库 | `uint2` 模拟 64-bit 位图、`ResolveVisFaceTexel`、`OctEncode/Decode`、`SampleCosineHemisphere` |
| [BrickVoxelize.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickVoxelize.usf) | `BrickVoxelizeTrianglesCS` | 保守 Akenine-Möller Tri-AABB（`HalfExtent = 0.505 × VoxelSize` 水密），按 `dot(TriNormal, kFaceNormals[f]) > 0.25` 隔离 6 朝向面 |
| [BrickFixHoles.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickFixHoles.usf) | `BrickFixHolesCS` | 剔除相邻体素实心的内部面；对有效空洞面先后执行 `3×3` 同平面邻域补洞与同体素自身均值 + 朝向法线兜底 |
| [BrickVisFaceCompact.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickVisFaceCompact.usf) | `BrickPrepareCompactCS`, `BrickVisFaceCompactCS`, `BrickClearCS` | 无竞争 `InterlockedAdd` 4 次跨页重试分配（零并发 Padding 浪费），同步写入 `BrickBitMask` / `BrickGroupBitMask` |
| [BrickReprojection.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickReprojection.usf) | `BrickReprojectTextureCS`, `BrickReprojectGroupMaskCS` | MapBox 越界平移复用 |
| [BrickGIHDDA.ush](../../Plugins/MobileBrickGI/Shaders/Private/BrickGIHDDA.ush) | `TraceBrickHDDA` | 参数化 3 级跳跃 HDDA（BrickGroup 16m → Brick 4m → VoxelGroup 1m → Voxel 0.5m），精确返回射线射入面 `HitFaceIdx` |
| [BrickDirectLighting.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickDirectLighting.usf) | `BrickCompactLightingFacesCS`, `BrickBuildIndirectArgsCS`, `BrickDirectLightingCS` | Indirect Dispatch 仅着色有效可见面 + HDDA ShadowRay + 半球朝向约束防背面漏光 |
| [BrickRadiosity.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickRadiosity.usf) | `BrickRadiosityCS` | `N` 条余弦半球 HDDA 读取 `BrickVisFacesLightingPrev` + 时域平滑（`0.35`） |
| [BrickGIScreenProbe.usf](../../Plugins/MobileBrickGI/Shaders/Private/BrickGIScreenProbe.usf) | `GenerateScreenProbesCS`, `ReprojectScreenProbesCS`, `TraceScreenProbesHDDACS`, `FilterScreenProbesCS`, `BuildScreenProbeMipmapCS`, `IntegrateScreenProbesCS`, `TemporalDenoiseCS`, `BrickGICompositeVS`, `BrickGICompositePS` | 固定子瓦片锚点、1/4 虚拟探针组、零 Typed UAV Load 全探针重投影、8×8 分层 R2 采样 + Probe 级时域累积、80×45 网格 `FilterScreenProbesCS`、3×3 `PLANE_WEIGHTING + Normal^6`、宽松统计边界时域降噪、HDR PS 合成 + 6 种 DebugView |

---

## 4. 与 SIGGRAPH 2024 原论文实现对照表（Design Review 透明度声明）

| 模块 | SIGGRAPH 2024 SmartGI 2.0 (BrickGI) 原版设计 | 本插件 `MobileBrickGI` 当前实现 | 差异说明与取舍理由 |
| :--- | :--- | :--- | :--- |
| **四级空间层级 & 9 纹理布局** | `0.5m` Voxel / `1m` VG / `4m` Brick / `16m` BG；`512×512×128 m`；核心 9 纹理 `28 MB` | ✅ **完全一致**（实测 `28.094 MB`） | 字节级对齐 |
| **6 朝向面 + `FixHoles` + `8×8` 页紧缩** | 6 面独立存储 + 3×3 同平面补洞 + 同体素兜底 + `InterlockedAdd` 页紧缩 | ✅ **完全一致**（并扩容至 12 页/Brick + 无竞争跨页重试 + 禁止反面回退） | 消除角部溢出与薄墙反面借光风险 |
| **两级 64-bit HDDA** | `BrickGroupBitMask` + `BrickBitMask` 跳跃 + 精确 `HitFaceIdx` | ✅ **完全一致**（`uint2` 兼容 ES3_1/Metal/Vulkan） | 全移动后端无 64-bit 扩展依赖 |
| **体素化方式（Bricklizer）** | 三轴正交 MultiView 硬件光栅化（支持材质贴图 UV 采样） | ⚠️ **GPU Compute 保守 Tri-AABB**（提取材质参数主色/自发光） | 为实现**零引擎源码修改的纯插件**且零 GS 依赖；贴图 UV 采样列为 M10（T-105） |
| **Screen Probe 重投影与降噪** | 1/4 虚拟探针组 + 历史→当前投影 + **八面体方向级 Radiance 时空滤波** + Mipmap 兜底 + `PLANE_WEIGHTING` | ⚠️ **标量 Irradiance 级时空滤波**（ADR-009 已补齐 Probe 级时域累积 + `FilterScreenProbesCS` + 多视口隔离 + 修正屏幕时域 Clamp） | 标量 Irradiance 级显著省移动显存与带宽；若需支持强方向性漫反射/粗糙高光，后续可扩展至八面体 SH/Radiance 级滤波 |
| **光照注入与多弹射** | Direct + HDDA ShadowRay + 可开关 Radiosity | ✅ **完全一致**（ADR-009 升级为 4×4 分层 R2 + `alpha=0.08` 消除体素呼吸闪烁） | 额外使用 `4 MB` `VisFacesDirectAtlas` 分离直照（T-102 可合并回 0 MB） |

---

## 5. 防漏光五重防线设计

1. **6 朝向面体素隔离**：同一 50cm 薄墙体素内，外侧 `-X` 面与内侧 `+X` 面独立存储反照率、法线与辐亮度。
2. **HDDA 射入面精确判定**：`TraceBrickHDDA` 按 DDA 跨步主轴方向确定射线进入体素的精确外表面 `HitFaceIdx`，绝不读取背面光照。
3. **Starting Point Offset**：探针与体素射线起点沿法线/面方向外推（`0.55–0.65 × VoxelSize`），避免体素自交。
4. **3×3 `PLANE_WEIGHTING + Normal^6` 滤波**：屏幕像素仅融合共面且法线一致的 Screen Probe，跨薄墙与尖锐转角权重指数衰减至 0。
5. **深度校验 + 3×3 邻域 Clamp**：时域去噪拒绝深度相对差 `> 8%` 的历史像素，并用当前帧 3×3 邻域包络裁切防拖影。

# Design 004: 世界空间预积分八面体辐照度探针技术架构（v2）

## 1. 核心区分：Radiance 图 vs 预积分 Irradiance 八面体图

对照本地 UE5 Lumen（`LumenScreenProbeFiltering.usf` / `PROBE_IRRADIANCE_FORMAT_OCT`）与 DDGI 设计：
- **Radiance 图**按入射光线方向存储 $L(\omega_i)$，像素级着色时必须做全半球余弦循环积分（Spec 004 v1 的 `+207%` 慢路径根因）；
- **预积分 Irradiance 八面体图**按接收法线方向 $n$ 在 **Probe 级**提前完成余弦卷积 $E(n) = \int_{\Omega^+} L(\omega_i)\max(n\cdot\omega_i, 0)\,d\omega_i$，像素级只需按世界法线 `OctEncode(n)` **单次硬件双线性采样（1-tap `SampleLevel`）**即可得到漫反射辐照度。

---

## 2. 数据布局与显存核算（`1280×720`，`80×45` 探针网格）

每个探针占用 `8×8` 纹素，其中内部 **`6×6` 为世界空间等面积八面体编码（`OctEncode / OctDecode`）**，外圈 **`1 px` 为 DDGI 无缝翻转边界**，确保硬件 `SF_Bilinear` 采样在任何法线方向上零跨图块渗色：

| 纹理 | 尺寸与格式 | 单张显存 | 生命周期与用途 |
| :--- | :--- | :--- | :--- |
| `ProbeRadianceAtlas`（已有） | `640×360 R11G11B10F` | `0.879 MB` | 保留用于 `DebugView 3` 原始光线图调试 |
| `PrevOcta`（外部历史） | `640×360 R11G11B10F` | `0.879 MB` | 上一帧提取的纯时域 `OctaTemporal` |
| `OctaReproj`（RDG 瞬态） | `640×360 R11G11B10F` | `0.879 MB` | `OctaReprojectCS` 写入、`Trace` 读取后即释放 |
| `OctaTemporal`（RDG 提取） | `640×360 R11G11B10F` | `0.879 MB` | `Trace` 预积分 + 时域 EMA 输出，**唯一提取至 `PrevOcta` 的缓冲** |
| `OctaFiltered`（RDG 瞬态） | `640×360 R11G11B10F` | `0.879 MB` | `OctaFilterCS` 只读滤波输出，供 `Integrate` / `Composite` 采样（**与已释放的 `OctaReproj` 在 RDG 瞬态堆内共享物理显存**） |

- **RDG 别名后净增显存**：`PrevOcta + OctaTemporal + max(OctaReproj, OctaFiltered) = 3 × 0.879 MB = +2.636 MB`（若不别名则为 `4 × 0.879 = +3.516 MB`）。
- 屏幕缓冲池总计：全分辨率 `11.536 → 14.172 MB`，半分辨率 `3.625 → 6.262 MB`；同时在 `!bUseL1SH` 下不再分配 12 张 `1×1` 死 `ProbeSH` RDG 纹理。

---

## 3. Pass 拓扑与 UAV 约束

```
GenerateScreenProbes → ReprojectScreenProbes → OctaReproject (世界空间同格重投影)
  → TraceScreenProbesHDDA (64光线 → groupshared 预积分 6×6+1px → 纯时域 EMA 写入 OctaTemporal)
  → OctaFilter (只读 OctaTemporal 做 3×3 空间双边滤波 → 写入 OctaFiltered，永不写回历史)
  → FilterScreenProbes / BuildScreenProbeMipmap (标量兜底与 DebugView 6)
  → IntegrateScreenProbes (3×3 高斯探针 + 1-tap 硬件双线性查表)
  → TemporalDenoise → BrickGIComposite (锚点直出 + 深度/法线校验 1-tap Octa 方向调制)
```

| Pass | 线程组 / 线程 | UAV 数 | 说明 |
| :--- | :--- | :---: | :--- |
| `OctaReprojectCS` | `8×8` 组 = 1 探针 | 1 | 世界空间同法线格跨帧重投影（消除切线极点失配） |
| `TraceScreenProbesHDDACS`（Octa 置换） | `8×8` 组 = 1 探针 | 3 | 64 线程各追 1 射线 → `groupshared`（`1.75 KB` TGSM）→ 64 线程并行预积分全部 `8×8` 格并做纯时域 EMA |
| `OctaFilterCS` | `8×8` 组 = 1 探针 | 1 | 纯只读 3×3 双边空域滤波（9 次读取，较 v1 减半），仅喂给下游 |
| `IntegrateScreenProbesCS`（Octa 置换） | `8×8` 像素组 | 1 | 3×3 探针 × 1-tap `SampleLevel`（总计 `≤ 9 tap`） |
| `BrickGICompositePS`（Half+Octa 置换） | 全屏 PS | 0 (1 RT) | 25% 偶像素锚点直出 + 非锚点 2×2 双边上采样 + 深度/法线校验 1-tap Octa 方向调制 |

全部 Pass 严格满足移动端 ES3.1 `≤ 8 UAV` 限制（最大 `5 UAV`），且 `ShouldCompilePermutation` 已裁剪互斥非法置换（`L1SH && Octa`、`Uniform && (L1SH || Octa)`）。

---

## 4. 关键算法细节

### 4.1 `6×6 + 1px` DDGI 无缝边界映射（`DecodeIrradianceOctaCellDir` / `SampleIrradianceOcta`）

- 内部有效纹素 `sx, sy ∈ [1, 6]` 映射到八面体坐标 `OctUV = (float2(sx, sy) - 0.5) / 6.0`；
- 外圈 `1 px` 边界（`sx ∈ {0, 7}` 或 `sy ∈ {0, 7}`）按八面体拓扑折叠：四角对角映射（如 `(0,0) ↔ (6,6)`），四边镜像翻转（如 `x=0 → (1, 7-y)`）；
- 像素端查表直接计算 `TilePx = ProbeCoord * 8 + (1.0 + OctEncode(WorldNorm) * 6.0)`，单次 `SampleLevel(LinearClampSampler, TilePx * InvAtlasSize, 0)` 即可在 `[1, 7]` 内部实现跨八面体接缝的完美硬件双线性插值。

### 4.2 共享内存控制变量余弦预积分（`TraceScreenProbesHDDACS`）

每个探针的 64 个线程在完成 5 级 64-bit HDDA 追踪后，将 `(RayDir, RayRadiance)` 写入 `groupshared`（`64 × 24B + 256B = 1.75 KB`），随后 64 个线程并行对应 `8×8` 中的每一个目标法线方向 `CellDir = DecodeIrradianceOctaCellDir(GroupThreadId.xy)`：

$$E(\text{CellDir}) = \frac{\pi}{\max\left(\sum_{k=0}^{63}\max(\text{CellDir}\cdot\omega_k, 0),\; 8.0\right)} \sum_{k=0}^{63} L_k \max(\text{CellDir}\cdot\omega_k, 0)$$

- 当 `CellDir == WorldNorm` 时，均匀半球 64 条样本的 $\sum \cos\theta_k \approx 32$，公式自然化简为无偏估计 $\frac{2\pi}{64}\sum L_k\cos\theta_k$，且自带控制变量（self-normalized）降方差效果；
- 当 `CellDir` 相对基面倾斜 `45°`（法线贴图/微面）时，分母自适应补偿下半球未追踪区域的立体角缺口，避免倾斜法线人为变暗；`max(..., 8.0)` 防止地平线以下出现 `0/0` 数值爆炸。
- 紧接着仅对有历史探针（`NormStat.w >= 2.5`）执行纯时域 EMA（`OctaTemporalAlpha = 0.14`）写入 `RWOctaTemporal`；`QuarterRate` 未追踪探针直接透传 `OctaReprojTex`，**彻底杜绝空域滤波写回历史导致的无限递归 IIR 模糊**。

### 4.3 `BrickGICompositePS` 性能与边缘安全修复（Spec 003 / 004 共享）

1. **25% 偶像素锚点快速路径**：当 `((LocalPx.x | LocalPx.y) & 1u) == 0u` 时直接 1-tap 读取 `PrevIndirectHistoryTex[LocalPx >> 1]` 返回，跳过整个 2×2 双边循环与额外法线解码，既零模糊又减载 25%；
2. **消除冗余深度读取**：当 `NormalDecodeMode == 1 | 2`（Desktop SM6 与 Mobile Deferred 直接由 `GBufferA` 解码法线）时，不再执行 4 次冗余的全分辨率 `SceneDepthTex.Load`；
3. **深度 + 法线双校验的 1-tap 方向调制**：半分辨率双边上采样后，仅当 `dot(FullNorm, AvgHalfNorm) < 0.995` 且目标探针满足 `ProbeDRel < 0.08 && dot(FullNorm, ProbeNS.xyz) > 0.25` 时，执行 1-tap `E(FullNorm) / E(AvgHalfNorm)` 调制（同时支持 `BRICKGI_L1_SH` 与 `BRICKGI_OCTA`），防止跨物体轮廓误借背景探针导致亮边。

---

## 5. Lumen 启发式可选加速开关（v0.4.2 新增）

对照本地 UE5 Lumen 源码（`LumenScreenProbeFiltering.usf` / `LumenScreenProbeGather.usf`），提供两项独立可开关的 Shader 置换用于性能/画质权衡：

1. **`r.BrickGI.OctaSHConv 0|1`（Probe 级 $O(N+M)$ SH3 归约预积分，置换 `BRICKGI_OCTA_SH_CONV`）**：
   - 在 `TraceScreenProbesHDDACS` 中使用 `groupshared float3 SharedSH3[9][64]`（连同 `SharedSteps` 共 `7.0 KB` TGSM，严守 ES3.1 `< 16 KB` 上限、零 Wave Ops 依赖）对 64 条光线做并行树归约（6 步）得到 9 系数 RGB SH3；
   - 随后 64 线程广播读取 `SharedSH3[0..8][0]`，各做 9 次 FMA 点积 `BrickGIDiffuseTransferSH3(CellDir)` 展开至 `6×6+1px` 世界空间八面体（并按 `max(0.5*(1+dot(CellDir, WorldNorm)), 0.25)` 补偿倾斜法线的上半球立体角缺口），将探针端卷积从 $64\times 64$ 降至 $O(N+M)$。
2. **`r.BrickGI.OctaStochastic 0|1`（Pixel 级 Lumen 风格 `2×2` 随机单探针采样，置换 `BRICKGI_OCTA_STOCHASTIC`）**：
   - 在 `IntegrateScreenProbesCS` 中仅评估 `2×2`（4 个）探针几何权重，利用时空 Interleaved Gradient Noise（IGN）按权重 CDF 随机抽取 **1 个探针**，全像素仅发出 **1 次** `OctaFilteredTex.SampleLevel`（附带极少 `<0.5%` 落空像素的 4 邻域兜底），将 `Integrate` 耗时直接压低超过 `50%`；代价是在缺少 Lumen Adaptive Probes 时，极窄条带与高频微面会出现轻微块感与时域方差上升（详见实验报告 §8）。

# Spec 004: 世界空间预积分八面体辐照度探针（Pre-Convolved Octahedral Irradiance Probes）

| 元数据 | 内容 |
| :--- | :--- |
| **Spec ID** | `004-octa-directional-probes`（v2 架构重构版） |
| **状态** | `Implemented & Verified (v2)` — AC-1 / AC-2 / AC-5 全面通过；v1 的 3 倍耗时、16px 天花板条纹、球体量化条带与递归 IIR 滤波均已彻底修复；AC-3 及全链路成本详见 [实验报告](./experiment_report.md) |
| **基准版本** | `v0.4.0-octa-ab` (`d325b46`) · 承接 [003-brixelizer-l1sh-halfres](../003-brixelizer-l1sh-halfres/spec.md) |
| **开关** | `r.BrickGI.Octa 0\|1`（默认 `0`；开启时强制关闭 `L1SH`）· `r.BrickGI.OctaTemporalAlpha`（默认 `0.14`） |
| **更新日期** | `2026-12-07` |

---

## 1. 背景与 v1 → v2 架构演进

Spec 001 的 Screen Probe 采用标量 Irradiance（每探针 1 个 RGB）；Spec 003 采用 L1 SH（4 组 RGB），但在掠射主导场景存在 `+3% ~ +10%` 固有亮度偏移（Zone 1 `MAE 5.66 / 255`）。

Spec 004 初版（`v0.4.0-octa-ab`）在 `IntegrateScreenProbesCS` 像素级对切线空间极坐标 `8×8` Radiance 图做了在线 `2×2 × 16 = 64 tap` 余弦积分，并将空域滤波后的 `OctaFiltered` 写回历史，导致四大缺陷：
1. `IntegrateScreenProbes` 暴涨 `+207%`（`0.029 → 0.089 ms`）；
2. `2×2` 探针覆盖在顶面天花板产生明显 `16 px` 竖条纹，`4×4` 离散采样在球体底部产生量化台阶；
3. 切线空间极坐标在 `|N.z| ≈ 0.999` 处存在极点翻转，跨探针滤波方向失配；
4. `OctaFiltered → PrevOcta` 递归 IIR 模糊放大了平面能量偏移（`+4 ~ +8 / 255`）并削弱方向对比度。

**Spec 004 v2 对照 UE5 Lumen (`PROBE_IRRADIANCE_FORMAT_OCT`) 与 DDGI 工业标准完成彻底重构**：
- **Probe 级共享内存预积分**：在 `TraceScreenProbesHDDACS` 中将 64 条世界空间光线直接余弦卷积为 **`6×6` 有效世界空间八面体 + `1 px` DDGI 无缝边界 = `8×8` Irradiance 图**，彻底告别像素级在线 Radiance 积分与极点翻转；
- **纯时域历史与只读空域滤波严格分离**：`OctaTemporal` 仅做时域 EMA（`alpha = 0.14`）并提取至 `PrevOcta`；`OctaFilterCS` 只读 `OctaTemporal` 产出 `OctaFiltered` 供下游采样，消除递归 IIR 模糊；
- **像素级 `3×3` 探针 + 1-tap 硬件双线性查表**：`IntegrateScreenProbesCS` 每探针仅 1 次 `SampleLevel`，总采样数由 `64 → ≤ 9`，并同步修复 `BrickGICompositePS`（25% 偶像素锚点直出、消除 SM6 冗余全分辨率深度读取、支持 Octa/L1SH 双模式深度+法线校验 1-tap 方向调制）。

| 对比维度 | 标量（001） | L1 SH（003） | Octa v1（旧） | **Octa v2（现行）** |
| :--- | :--- | :--- | :--- | :--- |
| 每探针存储 | `1 × RGB` | `4 × RGB` | `8×8` 切线极坐标 Radiance | **`6×6+1px` 世界空间预积分 Irradiance** |
| 像素级每探针采样 | `1 Load` | `3 Load` + Geomerics | `16 SampleLevel`（总 64） | **`1 SampleLevel`（3×3 总 ≤ 9）** |
| 平面辐照度精度（ES31 Z1 MAE） | 参考基准 | `5.66 / 255`（`2.22%`） | `3.22 / 255`（`1.26%`） | **`1.73 / 255`（`0.68%`，优 L1SH 3.3×）** |
| `Integrate` 全/半分辨率（ES31 Z1） | `0.028 / 0.012 ms` | `0.041 / 0.014 ms` | `0.089 / 0.026 ms` | **`0.037 / 0.015 ms`（较 v1 快 2.4× / 1.7×）** |
| 显存增量（`1280×720`） | — | `+0.267 MB` | `+2.636 MB` | `+2.636 MB`（RDG 瞬态别名后） |

---

## 2. 验收标准与实测结论

通过 `-BrickGIOctaABTest`（115 步，含新增子探针高频起伏墙）在 `PCD3D_ES3_1` 与 `PCD3D_SM6` 下对比 `M0_Base`、`M1_Octa`、`M2_Half`、`M3_OctaHalf`：

| 验收项 | 指标与通过标准 | v2 实测结论 |
| :--- | :--- | :--- |
| **AC-1 平面辐照度等价** | `Octa` vs `Base` 在 Zone 1 / Zone 4 最终画面 `MAE < 4.0 / 255` | **PASS**（`ES31: 1.73 / 0.73`，`SM6: 2.03 / 0.67`，较 v1 误差砍半，较 L1SH 低 `3.2× ~ 6.0×`） |
| **AC-2 薄墙防漏光** | Zone 2 `0.5m` 薄墙暗室零漏光 | **PASS**（`ES31: [3.39, 6.45, 9.49]`，`SM6: [3.65, 7.02, 10.52]`） |
| **AC-3 曲面与子探针细节** | 光滑球体消除量化条带 + 高频子探针起伏墙（`~6.9px` 微面）定量对比 | **视觉伪影消除（球体无台阶、天花板无条纹，起伏墙无 L1SH 黑块）**；但因 `±45°` 折面正交（`dot=0`）触发探针法线权重过滤，方向对比度与标量持平（`41.00 vs 41.44`），未显著超越标量 |
| **AC-4 全链路成本诚实核算** | 纳入 `OctaReproject + OctaFilter + Integrate + Denoise + Composite` 全链路耗时 | **已如实记录**：`Integrate` 较 v1 大降 `-58%`（`0.089 → 0.037 ms`），但全后处理链总计仍比 `Base` 高 `+47%`（`ES31`）/ `+20%`（`SM6`），源于 `OctaReproject + OctaFilter`（`0.020 ms`）与 `Composite` 上采样开销 |
| **AC-5 稳定性与编译** | 双端零警告零 RDG `ensure`；`OctaHalf` 静止 8 帧 `MAE < 0.5 / 255` | **PASS**（`ES31: 0.168 ~ 0.177`，对 T0 最大 `0.397`；`SM6: 0.248 ~ 0.259`，最大 `0.408`） |

> [!IMPORTANT]
> **工程结论**：v2 彻底修复了 v1 的性能倒退与全部视觉伪影，并证明**世界空间预积分八面体在物理精度（MAE 低 `3.2× ~ 6.0×`）和极端微面鲁棒性（无 Mipmap 黑块）上全面优于 L1 SH**。但在 `720p` 移动端预算下，相比 `M2_Half`（纯半分辨率标量探针：`3.625 MB`、全后处理链净省 `6% ~ 23%`），`Octa` 仍需多付 `+2.64 MB` 显存与 `+0.020 ms` 额外 Pass 成本。因此默认配置保持 **`r.BrickGI.Octa = 0`**，作为高品质可选方向探针方案保留。

---

## 3. 关联文档

- [详细架构设计](./design.md)
- [A/B 实测对比实验报告（含 v1 vs v2 全面矫正数据）](./experiment_report.md)
- [上级规格索引](../README.md)

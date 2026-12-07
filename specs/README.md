# BrickGIProject Spec 索引与开发追踪规范

本目录采用 **Spec-Driven Development（规格驱动开发）** 模式，将项目的技术调研、需求规格、详细架构设计、架构决策（ADR）、任务进度与实测验证报告以纯 Markdown + 归档截图的方式随代码库版本化管理，方便团队进行 **Design Review**、**里程碑跟踪** 与 **性能回归对比**。

---

## 1. Spec 清单与当前状态

| Spec ID | 特性名称 | 状态 | 目标引擎 | 负责人 / 评审状态 | 入口文档 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **001** | **MobileBrickGI（UE 5.8.4 移动端纯动态体素全局光照插件）** | `Implemented & Verified` | UE 5.8.4 (`ES3_1` + `SM6`) | 基线已提交 `v0.1.0-verified` | [001-mobile-brickgi/spec.md](./001-mobile-brickgi/spec.md) |
| **002** | **VoxelRT 启发式无除法整数 HDDA 与 256 KB 叶子层位图优化实验** | `Implemented & Verified` | UE 5.8.4 (`ES3_1` + `SM6`) | Round 3 双端验收通过 (`v0.2.0-voxelrt-ab`) | [002-voxelrt-hdda-optimization/spec.md](./002-voxelrt-hdda-optimization/spec.md) |
| **003** | **Brixelizer GI 启发式 L1 SH 方向探针与半分辨率双边上采样** | `Implemented & Verified`（AC 3 / 5 通过，AC-3 部分通过，AC-4 未证实） | UE 5.8.4 (`ES3_1` + `SM6`) | A/B 双端实测完成 (`v0.3.0-brixel-ab`) | [003-brixelizer-l1sh-halfres/spec.md](./003-brixelizer-l1sh-halfres/spec.md) |
| **004** | **世界空间预积分八面体辐照度探针（`r.BrickGI.Octa` v2）** | `Implemented & Verified (v2)`（AC-1 / 2 / 5 通过；`Integrate` 较 v1 快 2.4×，消除条纹/量化/IIR 模糊，平面误差优于 L1 SH 3~6×；默认关闭） | UE 5.8.4 (`ES3_1` + `SM6`) | v2 架构重构与全指标矫正完成 (`v0.4.1-octa-preconvolved`) | [004-octa-directional-probes/spec.md](./004-octa-directional-probes/spec.md) |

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

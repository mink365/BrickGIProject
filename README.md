# BrickGIProject

Unreal Engine 5.8 benchmark, verification, and Spec-Driven Development repository for **[MobileBrickGI](https://github.com/mink365/MobileBrickGI)** — a zero-engine-modification pure dynamic voxel Global Illumination plugin for Mobile (`ES3_1`) and Desktop (`SM6`).

---

## Repository Layout

- **`Plugins/MobileBrickGI`** *(Git Submodule → [mink365/MobileBrickGI](https://github.com/mink365/MobileBrickGI))*: Standalone UE 5.8 GI plugin.
- **`Source/BrickGIProject/`**: Automated benchmark harness (`ABrickGITestHarness`, `ABrickGITestGameMode`) supporting `-BrickGIBench`, `-BrickGIABTest`, `-BrickGIBrixelABTest`, `-BrickGIOctaABTest`, `-BrickGIOctaOptABTest`, `-BrickGIAdaptiveABTest`, `-BrickGISponzaTest`, and `-BrickGIHwVoxABTest`.
- **`Content/Maps/`**:
  - `L_BrickGI_Test.umap`: 4-zone verification map (Zone 1 Cornell Color Bleed, Zone 2 `0.5m` Thin-Wall Anti-Leak, Zone 3 Dynamic Moving Objects, Zone 4 Multi-Pillar Corridor).
  - `L_Sponza_BrickGI.umap`: Classic Crytek Sponza architectural GI test level (262,267 tris, 25 PBR materials, `25 cm` voxels). Reconstruct assets via `Scripts/import_sponza_and_build_map.py`.
- **`Scripts/`**: Python `ProfileGPU` log parsers, image quality analyzers, and Sponza glTF importer.
- **`specs/`**: Full Spec-Driven Development documentation (`spec.md`, `design.md`, `experiment_report.md`, and side-by-side comparison PNGs) for **Specs 001–006**. See [specs/README.md](./specs/README.md).

---

## Quick Start

Clone with submodules so `Plugins/MobileBrickGI` is pulled automatically:

```bash
git clone --recursive https://github.com/mink365/BrickGIProject.git
```

If already cloned without `--recursive`:

```bash
git submodule update --init --recursive
```

---

## Spec Milestones

| Spec | Feature | Tag | Report |
| :--- | :--- | :--- | :--- |
| **001** | MobileBrickGI Baseline (SIGGRAPH 2024 Brick GI) | `v0.1.0-verified` | [specs/001-mobile-brickgi](./specs/001-mobile-brickgi/spec.md) |
| **002** | VoxelRT Integer Bitmask HDDA + 256 KB Leaf Mask | `v0.2.0-voxelrt-ab` | [specs/002-voxelrt-hdda-optimization](./specs/002-voxelrt-hdda-optimization/spec.md) |
| **003** | Brixelizer L1 SH Probes + Half-Res Bilateral Upsample | `v0.3.0-brixel-ab` | [specs/003-brixelizer-l1sh-halfres](./specs/003-brixelizer-l1sh-halfres/spec.md) |
| **004** | World-Space Pre-Convolved Octahedral Probes + SH3 / Stochastic Opts | `v0.4.2-octa-lumen-opts` | [specs/004-octa-directional-probes](./specs/004-octa-directional-probes/spec.md) |
| **005** | Mobile-Friendly Lumen Adaptive Screen Probes (`r.BrickGI.AdaptiveProbes`) | `v0.5.0-adaptive-probes` | [specs/005-lumen-adaptive-probes](./specs/005-lumen-adaptive-probes/spec.md) |
| **006** | Zero-Engine-Mod 3-Axis HW Raster Voxelizer (`r.BrickGI.HwVoxelize`) + Crytek Sponza | `v0.6.0-hw-voxelizer` | [specs/006-hw-3axis-voxelization](./specs/006-hw-3axis-voxelization/spec.md) |
| **007** | macOS (M3 Max) & iOS (iPhone 17 Pro Max) Metal Port, Fixes & `≤ 2 ms` Optimization | `v0.7.0-ios-metal` | [specs/007-macos-ios-metal-verification](./specs/007-macos-ios-metal-verification/experiment_report.md) |

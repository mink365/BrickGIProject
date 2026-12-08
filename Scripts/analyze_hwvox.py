"""Spec 006: Zero-Engine-Modification 3-Axis Hardware Rasterization Voxelizer A/B analyzer.

Usage:
    python Scripts/analyze_hwvox.py [--assets]
"""
import re
import sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw

import analyze_brixelab as ab

ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = ROOT / "specs/006-hw-3axis-voxelization/assets"

MODES = ["H0_ComputeVox", "H1_HwRaster3Axis"]
VOX_PASSES = [
    "BrickGI.VoxelizeAndCompact",
    "VoxelizeTriangles",
    "BrickGI.HwVoxelize3Axis",
    "HwVoxelize3AxisRaster",
    "BrickVoxelResolve",
    "BrickGI.FinalGather",
    "MobileBrickGI",
]


def parse_hwvox_log(log_path: Path):
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    err_count = sum(
        1 for l in text.splitlines()
        if any(k in l for k in ("Error:", "Fatal", "Ensure", "Assertion"))
    )
    prof, _ = ab.parse_log(log_path)
    stats = {}
    cur_stats = None
    for line in text.splitlines():
        ms = re.search(r"=== BRIXEL_STATS: ([A-Za-z0-9_]+) ===", line)
        if ms:
            cur_stats = ms.group(1)
            continue
        if cur_stats and "Active Bricks:" in line:
            stats[cur_stats] = line.strip()
            cur_stats = None
    return err_count, prof, stats


def fmt_incl(bucket):
    if not bucket:
        return "—"
    vals = bucket.get("incl") or bucket.get("excl") or []
    if not vals:
        return "—"
    return ab.fmt(vals)


def load_rgb(path: Path):
    return np.asarray(Image.open(path).convert("RGB"), dtype=np.float64)


def make_side_by_side(left_path: Path, right_path: Path, left_lbl: str, right_lbl: str, out_path: Path):
    im_l = Image.open(left_path).convert("RGB")
    im_r = Image.open(right_path).convert("RGB")
    w, h = im_l.size
    canvas = Image.new("RGB", (w * 2 + 8, h + 36), (18, 18, 22))
    canvas.paste(im_l, (0, 36))
    canvas.paste(im_r, (w + 8, 36))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, w, 34], fill=(28, 32, 42))
    draw.rectangle([w + 8, 0, w * 2 + 8, 34], fill=(28, 42, 34))
    draw.text((14, 10), left_lbl, fill=(240, 240, 245))
    draw.text((w + 22, 10), right_lbl, fill=(210, 255, 220))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def run(export_assets: bool = False):
    print("=================================================================")
    print("SPEC 006: ZERO-ENGINE-MOD 3-AXIS HW RASTERIZATION VOXELIZER A/B")
    print("=================================================================")

    for fl, sfx in [("MobileES31", "ES31"), ("DesktopSM6", "SM6")]:
        sponza_log = ROOT / f"Saved/Logs/HwVoxAB_Sponza_{sfx}.log"
        test_log = ROOT / f"Saved/Logs/HwVoxAB_Test_{sfx}.log"
        s_err, s_prof, s_stats = parse_hwvox_log(sponza_log)
        t_err, t_prof, t_stats = parse_hwvox_log(test_log)

        print(f"\n######## {fl} (Sponza ERR={s_err}, Test ERR={t_err}) ########")
        print("\n## Brick / Page Counts (BrickGI.DumpStats)")
        for label, d in [("Sponza", s_stats), ("Test", t_stats)]:
            for m in MODES:
                k = f"{label}_{m}"
                if k in d:
                    print(f"  {k}: {d[k]}")

        print("\n## Sponza Active Voxelization GPU Time (k=15 bricks/frame, 262k tris, 25 PBR mats, ms)")
        print("| Pass (Inclusive) | H0_ComputeVox | H1_HwRaster3Axis |")
        print("| :--- | :--- | :--- |")
        for pn in VOX_PASSES:
            b0 = s_prof.get("Sponza_ActiveVox15_H0_ComputeVox", {}).get(pn)
            b1 = s_prof.get("Sponza_ActiveVox15_H1_HwRaster3Axis", {}).get(pn)
            if b0 or b1:
                print(f"| `{pn}` | {fmt_incl(b0)} | {fmt_incl(b1)} |")

        print("\n## Sponza Steady-State GPU Time (0 dirty bricks, ms)")
        print("| Pass (Inclusive) | H0_ComputeVox | H1_HwRaster3Axis |")
        print("| :--- | :--- | :--- |")
        for pn in ["BrickGI.FinalGather", "MobileBrickGI"]:
            b0 = s_prof.get("Sponza_Steady_H0_ComputeVox", {}).get(pn)
            b1 = s_prof.get("Sponza_Steady_H1_HwRaster3Axis", {}).get(pn)
            if b0 or b1:
                print(f"| `{pn}` | {fmt_incl(b0)} | {fmt_incl(b1)} |")

        print("\n## L_BrickGI_Test Zone 3 Dynamic Moving Re-Voxelization GPU Time (ms)")
        print("| Pass (Inclusive) | H0_ComputeVox | H1_HwRaster3Axis |")
        print("| :--- | :--- | :--- |")
        for pn in VOX_PASSES:
            b0 = t_prof.get("Test_Z3_DynVox_H0_ComputeVox", {}).get(pn)
            b1 = t_prof.get("Test_Z3_DynVox_H1_HwRaster3Axis", {}).get(pn)
            if b0 or b1:
                print(f"| `{pn}` | {fmt_incl(b0)} | {fmt_incl(b1)} |")

        # Visual metrics: Sponza + Cornell + Zone 2 Anti-Leak
        s_dir = ROOT / f"Saved/Screenshots/BrickGI_HwVoxAB_Sponza/{fl}"
        t_dir = ROOT / f"Saved/Screenshots/BrickGI_HwVoxAB_Test/{fl}"

        print("\n## Visual Parity & Per-Pixel Texture Fidelity Metrics (0-255)")
        # 1. Cornell Z1 Parity
        z1_0 = load_rgb(t_dir / "Test_Z1_H0_ComputeVox_Final.png")
        z1_1 = load_rgb(t_dir / "Test_Z1_H1_HwRaster3Axis_Final.png")
        z1_v0 = load_rgb(t_dir / "Test_Z1_H0_ComputeVox_Voxel6Face.png")
        z1_v1 = load_rgb(t_dir / "Test_Z1_H1_HwRaster3Axis_Voxel6Face.png")
        print(f"  Cornell Z1 Final MAE(H0 vs H1): {np.abs(z1_0 - z1_1).mean():.2f}")
        print(f"  Cornell Z1 Voxel6Face MAE(H0 vs H1): {np.abs(z1_v0 - z1_v1).mean():.2f}")
        print(f"    Red Wall Voxel6Face  H0={z1_v0[200:500,100:250].mean(axis=(0,1)).round(1)} | H1={z1_v1[200:500,100:250].mean(axis=(0,1)).round(1)}")
        print(f"    Green Wall Voxel6Face H0={z1_v0[200:500,1000:1150].mean(axis=(0,1)).round(1)} | H1={z1_v1[200:500,1000:1150].mean(axis=(0,1)).round(1)}")

        # 2. Zone 2 0.5m ThinWall Anti-Leak
        z2_0 = load_rgb(t_dir / "Test_Z2_H0_ComputeVox_AntiLeak.png")
        z2_1 = load_rgb(t_dir / "Test_Z2_H1_HwRaster3Axis_AntiLeak.png")
        z2_i0 = load_rgb(t_dir / "Test_Z2_H0_ComputeVox_IndirectOnly.png")
        z2_i1 = load_rgb(t_dir / "Test_Z2_H1_HwRaster3Axis_IndirectOnly.png")
        print(f"  Zone 2 ThinWall Anti-Leak Final mean RGB: H0={z2_0.mean(axis=(0,1)).round(2)} | H1={z2_1.mean(axis=(0,1)).round(2)}")
        print(f"  Zone 2 ThinWall IndirectOnly mean RGB:    H0={z2_i0.mean(axis=(0,1)).round(2)} | H1={z2_i1.mean(axis=(0,1)).round(2)}")

        # 3. Sponza Cam2 Curtain Spatial Texture Detail (std dev inside green embroidered curtain box y=140..540, x=320..600)
        c2_v0 = load_rgb(s_dir / "Sponza_Cam2_H0_ComputeVox_Voxel6Face.png")
        c2_v1 = load_rgb(s_dir / "Sponza_Cam2_H1_HwRaster3Axis_Voxel6Face.png")
        roi0 = c2_v0[180:520, 340:580]
        roi1 = c2_v1[180:520, 340:580]
        # Chromatic variation R-G std captures the gold medallion embroidered onto the green drape!
        rg0_std = float((roi0[:, :, 0] - roi0[:, :, 1]).std())
        rg1_std = float((roi1[:, :, 0] - roi1[:, :, 1]).std())
        c1_f0 = load_rgb(s_dir / "Sponza_Cam1_H0_ComputeVox_Final.png")
        c1_f1 = load_rgb(s_dir / "Sponza_Cam1_H1_HwRaster3Axis_Final.png")
        c2_f0 = load_rgb(s_dir / "Sponza_Cam2_H0_ComputeVox_Final.png")
        c2_f1 = load_rgb(s_dir / "Sponza_Cam2_H1_HwRaster3Axis_Final.png")
        print(f"  Sponza Cam2 Green Curtain Voxel (R-G) Texture StdDev: H0={rg0_std:.2f} (flat avg) -> H1={rg1_std:.2f} ({rg1_std/max(rg0_std,1e-3):.2f}x richer spatial chroma!)")
        print(f"  Sponza Cam1 Final Mean RGB: H0={c1_f0.mean(axis=(0,1)).round(1)} | H1={c1_f1.mean(axis=(0,1)).round(1)} | MAE={np.abs(c1_f0 - c1_f1).mean():.2f}")
        print(f"  Sponza Cam2 Final Mean RGB: H0={c2_f0.mean(axis=(0,1)).round(1)} | H1={c2_f1.mean(axis=(0,1)).round(1)} | MAE={np.abs(c2_f0 - c2_f1).mean():.2f}")

    if export_assets:
        s_es = ROOT / "Saved/Screenshots/BrickGI_HwVoxAB_Sponza/MobileES31"
        s_sm = ROOT / "Saved/Screenshots/BrickGI_HwVoxAB_Sponza/DesktopSM6"
        t_es = ROOT / "Saved/Screenshots/BrickGI_HwVoxAB_Test/MobileES31"
        make_side_by_side(
            s_es / "Sponza_Cam2_H0_ComputeVox_Voxel6Face.png",
            s_es / "Sponza_Cam2_H1_HwRaster3Axis_Voxel6Face.png",
            "ES31 H0: Compute Tri-AABB (Flat Avg Texture RGB)",
            "ES31 H1: 3-Axis HW Raster (Full UE Material Graph + Gold Medallion & AlphaTest Ivy)",
            ASSETS_DIR / "01_ES31_Sponza_Cam2_Voxel6Face_H0_vs_H1.png",
        )
        make_side_by_side(
            s_es / "Sponza_Cam1_H0_ComputeVox_Voxel6Face.png",
            s_es / "Sponza_Cam1_H1_HwRaster3Axis_Voxel6Face.png",
            "ES31 H0: Compute Tri-AABB Voxel6Face (Cam1 Atrium)",
            "ES31 H1: 3-Axis HW Raster Voxel6Face (Cam1 Atrium, Textured Stone & Curtains)",
            ASSETS_DIR / "02_ES31_Sponza_Cam1_Voxel6Face_H0_vs_H1.png",
        )
        make_side_by_side(
            s_es / "Sponza_Cam2_H0_ComputeVox_Final.png",
            s_es / "Sponza_Cam2_H1_HwRaster3Axis_Final.png",
            "ES31 H0: Compute Tri-AABB Final GI (Cam2 Curtains)",
            "ES31 H1: 3-Axis HW Raster Final GI (Cam2 Curtains)",
            ASSETS_DIR / "03_ES31_Sponza_Cam2_Final_H0_vs_H1.png",
        )
        make_side_by_side(
            s_sm / "Sponza_Cam2_H0_ComputeVox_Voxel6Face.png",
            s_sm / "Sponza_Cam2_H1_HwRaster3Axis_Voxel6Face.png",
            "SM6 H0: Compute Tri-AABB Voxel6Face (Cam2 Curtains)",
            "SM6 H1: 3-Axis HW Raster Voxel6Face (Cam2 Curtains, Substrate PBR)",
            ASSETS_DIR / "04_SM6_Sponza_Cam2_Voxel6Face_H0_vs_H1.png",
        )
        make_side_by_side(
            t_es / "Test_Z1_H0_ComputeVox_Final.png",
            t_es / "Test_Z1_H1_HwRaster3Axis_Final.png",
            "ES31 H0: Compute Tri-AABB Cornell Z1 Final",
            "ES31 H1: 3-Axis HW Raster Cornell Z1 Final (MID Color Parity)",
            ASSETS_DIR / "05_ES31_Cornell_Z1_Final_H0_vs_H1.png",
        )
        make_side_by_side(
            t_es / "Test_Z2_H0_ComputeVox_AntiLeak.png",
            t_es / "Test_Z2_H1_HwRaster3Axis_AntiLeak.png",
            "ES31 H0: Compute Tri-AABB Zone 2 0.5m ThinWall Anti-Leak",
            "ES31 H1: 3-Axis HW Raster Zone 2 0.5m ThinWall Anti-Leak",
            ASSETS_DIR / "06_ES31_Zone2_ThinWall_AntiLeak_H0_vs_H1.png",
        )
        print(f"\nExported 6 Spec 006 comparison PNGs to {ASSETS_DIR}")


if __name__ == "__main__":
    run(export_assets="--assets" in sys.argv)

#!/usr/bin/env python3
"""Run supplemental iOS verification tests for Spec 007 without recompiling.

Tasks:
  1. h_quality : Full 4-zone -BrickGIBench WITH screenshots for Config H
                 (1912x880, HalfRes=1, HwVox=1, L1SH=0, 32-Ray, LightInt=2,
                  Adaptive=3, Hold=30, Light12/Rays8) + automated quality & MAE report.
  2. dyn_12_8  : -BrickGIAdaptiveDynTest with Light12/Rays8 + Adaptive=3 + Hold=30,
                 comparing convergence curves against existing 32/16 dyn_base & dyn_gate.

Usage:
  Scripts/run_supplemental_ios.py                        # Run both h_quality and dyn_12_8
  Scripts/run_supplemental_ios.py --tasks h_quality      # Only Config H 4-zone quality/screenshots
  Scripts/run_supplemental_ios.py --tasks dyn_12_8       # Only Light12/Rays8 dynamic convergence
  Scripts/run_supplemental_ios.py --analyze-only         # Re-run analysis on already-pulled files
"""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
VENV_PYTHON = pathlib.Path("/Users/ruikou/.venvs/brickgi/bin/python3")

sys.path.insert(0, str(SCRIPT_DIR))
import rerun_sec41_ios as ios  # noqa: E402

H_CVARS = ios.CONFIG_CVARS["H"]
DYN_12_8_CVARS = (
    "r.BrickGI.AdaptiveLightingInterval=3,"
    "r.BrickGI.AdaptiveChangeHoldUpdates=30,"
    "r.BrickGI.LightingBricksPerFrame=12,"
    "r.BrickGI.RadiosityRays=8"
)

REMOTE_BENCH_SHOTS = "Documents/BrickGIProject/Saved/Screenshots/BrickGI_Bench/MobileES31"
REMOTE_DYN_SHOTS = "Documents/BrickGIProject/Saved/Screenshots/BrickGI_AdaptiveDyn/MobileES31"


def py_for_imaging() -> str:
    return str(VENV_PYTHON) if VENV_PYTHON.is_file() else sys.executable


def launch_and_wait(env: dict[str, str], devicectl_id: str, cmdline: str, log_path: pathlib.Path, label: str) -> None:
    with tempfile.NamedTemporaryFile(prefix="uecommandline_", suffix=".txt", mode="w", encoding="utf-8", delete=False) as tf:
        tf.write(cmdline)
        cmd_file = pathlib.Path(tf.name)
    try:
        print(f"[{label}] Uploading uecommandline.txt -> {cmdline}", flush=True)
        ios.copy_to_device(env, devicectl_id, cmd_file, ios.REMOTE_CMDLINE)
    finally:
        cmd_file.unlink(missing_ok=True)

    print(f"[{label}] Launching {ios.BUNDLE_ID} (waiting for app exit)...", flush=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", encoding="utf-8") as llog:
        subprocess.run(
            [
                "xcrun", "devicectl", "device", "process", "launch",
                "--device", devicectl_id,
                "--terminate-existing",
                "--console",
                ios.BUNDLE_ID,
            ],
            env=env,
            stdout=llog,
            stderr=subprocess.STDOUT,
            check=True,
        )


def pull_dir(env: dict[str, str], devicectl_id: str, remote_dir: str, local_dir: pathlib.Path) -> None:
    if local_dir.exists():
        shutil.rmtree(local_dir)
    local_dir.mkdir(parents=True, exist_ok=True)
    ios.copy_from_device(env, devicectl_id, remote_dir, local_dir)


def analyze_h_quality(h_shots: pathlib.Path) -> str:
    code = r"""
import pathlib, sys
import numpy as np
from PIL import Image

h_dir = pathlib.Path(sys.argv[1])
d_dir = pathlib.Path(sys.argv[2])
e_dir = pathlib.Path(sys.argv[3])

def load(p):
    with Image.open(p) as im:
        return np.asarray(im.convert("RGB"), dtype=np.float32)

def mae(a, b):
    return float(np.abs(a - b).mean())

def crop_mean(img, y0, y1, x0, x1):
    H, W, _ = img.shape
    sub = img[int(H*y0):int(H*y1), int(W*x0):int(W*x1)]
    return sub.mean(axis=(0, 1))

lines = ["### Config H (1912x880, Latest Opt) 4-Zone Quality Report"]
z1_dir = load(h_dir / "01_Z1_Cornell_DirectOnly.png")
z1_off = load(h_dir / "02_Z1_Cornell_BrickGI_RadOff.png")
z1_on  = load(h_dir / "03_Z1_Cornell_BrickGI_RadOn.png")
z1_ind = load(h_dir / "04_Z1_Cornell_IndirectOnly.png")

bw_dir = crop_mean(z1_dir, 0.30, 0.60, 0.38, 0.62).mean()
bw_off = crop_mean(z1_off, 0.30, 0.60, 0.38, 0.62).mean()
bw_on  = crop_mean(z1_on,  0.30, 0.60, 0.38, 0.62).mean()
lines.append(f"- Zone 1 Cornell BackWall Luma (Direct->RadOff->RadOn): {bw_dir:.2f} -> {bw_off:.2f} -> {bw_on:.2f} ({(bw_on-bw_off)/max(bw_off,1e-6)*100:+.1f}%)")

left_rgb  = crop_mean(z1_ind, 0.35, 0.70, 0.22, 0.38)
right_rgb = crop_mean(z1_ind, 0.35, 0.70, 0.62, 0.78)
lines.append(f"- Zone 1 Indirect Color Bleed: Left(R-G)={left_rgb[0]-left_rgb[1]:+.2f}, Right(G-R)={right_rgb[1]-right_rgb[0]:+.2f}")

t_imgs = [load(h_dir / f"04_Indir_T{i}.png") for i in range(1, 8) if (h_dir / f"04_Indir_T{i}.png").is_file()]
if len(t_imgs) >= 2:
    jit = [mae(t_imgs[i], t_imgs[i+1]) for i in range(len(t_imgs)-1)]
    lines.append(f"- Zone 1 Temporal Jitter (T1..T{len(t_imgs)} IndirectOnly MAE/255): mean={np.mean(jit):.3f}, max={np.max(jit):.3f}")

z2_gi  = load(h_dir / "08_Z2_ThinWall_BrickGI_AntiLeak.png")
z2_ind = load(h_dir / "09_Z2_ThinWall_IndirectOnly.png")
z2_rgb = z2_gi.mean(axis=(0, 1))
z2_ind_rgb = z2_ind.mean(axis=(0, 1))
lines.append(f"- Zone 2 0.5m ThinWall Anti-Leak RGB: Final=[{z2_rgb[0]:.2f}, {z2_rgb[1]:.2f}, {z2_rgb[2]:.2f}], Indirect=[{z2_ind_rgb[0]:.2f}, {z2_ind_rgb[1]:.2f}, {z2_ind_rgb[2]:.2f}]")

z3_b = load(h_dir / "10b_Z3_Before_IndirectOnly.png")
z3_a = load(h_dir / "11b_Z3_After_IndirectOnly.png")
lines.append(f"- Zone 3 Dynamic Move IndirectOnly MAE/255: {mae(z3_b, z3_a):.2f}")

z4_dir = load(h_dir / "12_Z4_Corridor_DirectOnly.png")
z4_gi  = load(h_dir / "13_Z4_Corridor_BrickGI.png")
lines.append(f"- Zone 4 Corridor Luma (Direct->BrickGI): {z4_dir.mean():.2f} -> {z4_gi.mean():.2f}")

for ref_name, ref_dir in [("Config D (L1SH=1, 64-Ray)", d_dir), ("Config E (L1SH=0, 64-Ray)", e_dir)]:
    ref_radon = ref_dir / "03_Z1_Cornell_BrickGI_RadOn.png"
    ref_z4    = ref_dir / "13_Z4_Corridor_BrickGI.png"
    if ref_radon.is_file():
        m_z1 = mae(z1_on, load(ref_radon))
        m_z4 = mae(z4_gi, load(ref_z4)) if ref_z4.is_file() else float("nan")
        lines.append(f"- Pixel MAE vs {ref_name}: Z1 RadOn={m_z1:.3f}/255 ({m_z1/2.55:.2f}%), Z4 Corridor={m_z4:.3f}/255")

print("\n".join(lines))
"""
    d_shots = PROJECT_DIR / "Saved" / "iPhone17ProMax_HalfResOpt" / "BrickGIProject" / "Saved" / "Screenshots" / "BrickGI_Bench" / "MobileES31"
    e_shots = PROJECT_DIR / "Saved" / "iPhone17ProMax_Scalar_Native" / "BrickGIProject" / "Saved" / "Screenshots" / "BrickGI_Bench" / "MobileES31"
    res = subprocess.run(
        [py_for_imaging(), "-c", code, str(h_shots), str(d_shots), str(e_shots)],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def run_h_quality(env: dict[str, str], devicectl_id: str, analyze_only: bool) -> None:
    out_dir = PROJECT_DIR / "Saved" / "iPhone17ProMax_H_Quality"
    shots_dir = out_dir / "shots"
    if not analyze_only:
        launch_and_wait(
            env,
            devicectl_id,
            f"-BrickGIBench -dpcvars={H_CVARS}",
            out_dir / "launch.log",
            "h_quality",
        )
        ios.copy_from_device(env, devicectl_id, ios.REMOTE_LOG, out_dir / "BrickGIProject.log")
        pull_dir(env, devicectl_id, REMOTE_BENCH_SHOTS, shots_dir)
        log_text = (out_dir / "BrickGIProject.log").read_text(errors="ignore")
        if "BRICKGI_BENCHMARK_COMPLETE" not in log_text:
            print("WARNING: h_quality log missing BRICKGI_BENCHMARK_COMPLETE!", file=sys.stderr)

    # devicectl copy from may nest MobileES31 inside shots_dir
    actual_shots = shots_dir / "MobileES31" if (shots_dir / "MobileES31").is_dir() else shots_dir
    report = analyze_h_quality(actual_shots)
    (out_dir / "quality_summary.md").write_text(report + "\n", encoding="utf-8")
    print("\n" + report + "\n", flush=True)
    print(f"Saved: {out_dir / 'quality_summary.md'}", flush=True)


def run_dyn_12_8(env: dict[str, str], devicectl_id: str, analyze_only: bool) -> None:
    gate_root = PROJECT_DIR / "Saved" / "iPhone17ProMax_AdaptiveGate"
    out_dir = gate_root / "dyn_gate_12_8"
    shots_dir = out_dir / "shots"
    if not analyze_only:
        launch_and_wait(
            env,
            devicectl_id,
            f"-BrickGIAdaptiveDynTest -dpcvars={DYN_12_8_CVARS}",
            out_dir / "launch.log",
            "dyn_12_8",
        )
        ios.copy_from_device(env, devicectl_id, ios.REMOTE_LOG, out_dir / "BrickGIProject.log")
        pull_dir(env, devicectl_id, REMOTE_DYN_SHOTS, shots_dir)
        log_text = (out_dir / "BrickGIProject.log").read_text(errors="ignore")
        if "BRICKGI_ADAPTDYN_COMPLETE" not in log_text:
            print("WARNING: dyn_12_8 log missing BRICKGI_ADAPTDYN_COMPLETE!", file=sys.stderr)

    actual_shots = shots_dir / "MobileES31" if (shots_dir / "MobileES31").is_dir() else shots_dir
    compare_dirs = []
    for sub in ["dyn_base/shots", "dyn_gate/shots"]:
        p = gate_root / sub
        if p.is_dir():
            compare_dirs.append(str(p))
    compare_dirs.append(str(actual_shots))

    res = subprocess.run(
        [py_for_imaging(), str(SCRIPT_DIR / "analyze_adaptive_dyn.py"), *compare_dirs],
        capture_output=True,
        text=True,
        check=True,
    )
    summary = res.stdout.strip()
    (out_dir / "dyn_12_8_summary.md").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary + "\n", flush=True)
    print(f"Saved: {out_dir / 'dyn_12_8_summary.md'}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Run supplemental iOS quality & dynamic convergence tests.")
    ap.add_argument(
        "--tasks",
        nargs="+",
        default=["h_quality", "dyn_12_8"],
        choices=["h_quality", "dyn_12_8"],
        help="Supplemental tasks to run (default: h_quality dyn_12_8)",
    )
    ap.add_argument("--device", default=os.environ.get("IOS_DEVICE_UDID", ""), help="Target iOS device UDID")
    ap.add_argument("--analyze-only", action="store_true", help="Skip device runs and analyze existing files")
    args = ap.parse_args()

    env: dict[str, str] = {}
    devicectl_id = ""
    if not args.analyze_only:
        env = ios.build_env(lock_medium=False)
        devicectl_id, _, label = ios.detect_ios_device(env, args.device)
        print(f"Target iOS Device: {label} (devicectl={devicectl_id})\n", flush=True)

    if "h_quality" in args.tasks:
        run_h_quality(env, devicectl_id, args.analyze_only)
    if "dyn_12_8" in args.tasks:
        run_dyn_12_8(env, devicectl_id, args.analyze_only)


if __name__ == "__main__":
    main()

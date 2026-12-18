#!/usr/bin/env python3
"""Benchmark active glossy/mirror Specular GI on L_Sponza_BrickGI (Case 4 Material Trio) on iPhone with Medium GPU lock."""
from __future__ import annotations

import argparse
import datetime as dt
import pathlib
import re
import shutil
import statistics as st
import subprocess
import sys
import time

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import rerun_sec41_ios as r41  # noqa: E402

BASE_SPONZA = (
    "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
    "r.BrickGI.AdaptiveProbes=0,r.BrickGI.LightingUpdateInterval=2,"
    "r.BrickGI.TileComposite=0,r.BrickGI.AdaptiveLightingInterval=3,"
    "r.BrickGI.AdaptiveChangeHoldUpdates=30,r.BrickGI.HwVoxelize=1,"
    "r.BrickGI.HalfRes=1,r.BrickGI.Octa=0,"
    "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8"
)

SPONZA_CONFIGS: dict[str, str] = {
    "C4_NoSpec_75": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=0,r.BrickGI.HalfProbeRays=1,r.BrickGI.L1SH=0,r.BrickGI.SpecularGI=0,r.ScreenPercentage=75",
    "C4_LegacyRT_75": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=0,r.BrickGI.HalfProbeRays=1,r.BrickGI.L1SH=0,r.BrickGI.SpecularGI=1,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=75",
    "C4_PureNeural_75": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=75",
    "C4_HybridMirror_75": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0.30,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=75",
    "C4_HybridMirror15_75": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0.15,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=75",
    "C4_HybridMirror08_75": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0.08,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=75",
    "C4_NoSpec_100": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=0,r.BrickGI.HalfProbeRays=1,r.BrickGI.L1SH=0,r.BrickGI.SpecularGI=0,r.ScreenPercentage=100",
    "C4_LegacyRT_100": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=0,r.BrickGI.HalfProbeRays=1,r.BrickGI.L1SH=0,r.BrickGI.SpecularGI=1,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=100",
    "C4_PureNeural_100": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=100",
    "C4_HybridMirror_100": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0.30,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=100",
    "C4_HybridMirror15_100": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0.15,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=100",
    "C4_HybridMirror08_100": f"{BASE_SPONZA},r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.NeuralMirrorMaxRoughness=0.08,r.BrickGI.SpecularMaxRoughness=0.65,r.ScreenPercentage=100",
}


def parse_sponza_log(log_path: pathlib.Path) -> dict[str, float | int | str]:
    txt = log_path.read_text(errors="ignore")
    ensures = len(re.findall(r"Ensure condition failed", txt))
    complete = "BRICKGI_JITTER_COMPLETE" in txt

    # Parse ProfileGPU blocks (UE 5.7+ columnar table format)
    # Match lines like: ┃ ... │ 0.347 ms ┃ ... │ 0.347 ms ┃ ... MobileBrickGI
    # Easier: split by "LogRHI: Display: ProfileGPU" or find every row with MobileBrickGI / BrickGIComposite / BasePass
    gi_vals: list[float] = []
    comp_vals: list[float] = []
    base_vals: list[float] = []

    for ln in txt.splitlines():
        if "LogRHI:" not in ln or "ms ┃" not in ln:
            continue
        # Extract inclusive ms (2nd ms column in UE 5.7 ProfileGPU table: self ms ┃ inclusive ms ┃ name)
        parts = ln.split("┃")
        if len(parts) < 5:
            continue
        name = parts[-2].strip()
        inc_m = re.search(r"(\d+\.\d+)\s*ms", parts[2])
        if not inc_m:
            continue
        ms = float(inc_m.group(1))
        if name == "MobileBrickGI":
            gi_vals.append(ms)
        elif name.startswith("BrickGIComposite"):
            comp_vals.append(ms)
        elif name == "BasePass":
            base_vals.append(ms)

    vram_m = re.search(r"Screen Probe History\s*:\s*([\d.]+)\s*MB", txt)
    probe_mb = float(vram_m.group(1)) if vram_m else 0.0
    bricks_m = re.search(r"Active Bricks:\s*(\d+)\s*/\s*(\d+)\s*\|\s*VisFace Pages:\s*(\d+)\s*/\s*(\d+)\s*\|\s*Pending Queue:\s*(\d+)", txt)
    active_bricks = int(bricks_m.group(1)) if bricks_m else -1
    alloc_pages = int(bricks_m.group(3)) if bricks_m else -1
    pending_q = int(bricks_m.group(5)) if bricks_m else -1
    return {
        "complete": int(complete),
        "ensures": ensures,
        "gi_ms": st.median(gi_vals) if gi_vals else -1.0,
        "comp_ms": st.median(comp_vals) if comp_vals else -1.0,
        "base_ms": st.median(base_vals) if base_vals else -1.0,
        "probe_mb": probe_mb,
        "active_bricks": active_bricks,
        "alloc_pages": alloc_pages,
        "pending_q": pending_q,
        "samples": len(gi_vals),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", nargs="+", default=list(SPONZA_CONFIGS.keys()))
    ap.add_argument("-n", "--repeats", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=180)
    ap.add_argument("--time-limit", type=int, default=30)
    ap.add_argument("--device", default="")
    ap.add_argument("--tag", default="", help="Optional output tag suffix (e.g. Pack6) to avoid overwriting previous runs")
    ap.add_argument("--capture-shot", action="store_true", help="Also capture 1 real iPhone PNG (without xctrace)")
    args = ap.parse_args()

    env = r41.build_env(True)
    devicectl_id, xctrace_id, label = r41.detect_ios_device(env, args.device)
    template = r41.DEFAULT_TEMPLATE
    print(f"Target iOS Device: {label} ({devicectl_id} / {xctrace_id})", flush=True)

    tag_sfx = f"_{args.tag}" if args.tag else ""
    summary_rows = []
    for cfg in args.configs:
        cvars = SPONZA_CONFIGS[cfg]
        out_dir = PROJECT_DIR / "Saved" / f"iPhone17ProMax_{cfg}{tag_sfx}_Med" / "repeats"
        out_dir.mkdir(parents=True, exist_ok=True)

        cmdline = (
            f"../../../BrickGIProject/BrickGIProject.uproject /Game/Maps/L_Sponza_BrickGI "
            f"-BrickGIJitterTest -BrickGITestCase=4 -BrickGIJitterWarmup={args.warmup} "
            f"-BrickGIJitterLightBricks=12 -BrickGIJitterView=0 -BrickGIJitterProfile -BrickGINoScreenshot "
            f"-dpcvars={cvars}"
        )
        cmd_file = out_dir / "uecommandline.txt"
        cmd_file.write_text(cmdline + "\n", encoding="utf-8")
        r41.copy_to_device(env, devicectl_id, cmd_file, r41.REMOTE_CMDLINE)

        run_stats = []
        med_pcts = []
        for idx in range(1, args.repeats + 1):
            trace_path = out_dir / f"run{idx}.trace"
            perf_xml = out_dir / f"perfstate_{idx}.xml"
            xlog = out_dir / f"xctrace_{idx}.log"
            for attempt in range(1, 4):
                print(f"[{cfg}] Run {idx}/{args.repeats} (Medium lock, attempt {attempt})...", flush=True)
                if trace_path.exists():
                    shutil.rmtree(trace_path)
                with xlog.open("w") as xf:
                    subprocess.run(
                        [
                            "xcrun", "xctrace", "record",
                            "--template", str(template),
                            "--device", xctrace_id,
                            "--time-limit", f"{args.time_limit}s",
                            "--output", str(trace_path),
                            "--launch", "--", r41.BUNDLE_ID,
                        ],
                        env=env, stdout=xf, stderr=subprocess.STDOUT, check=False,
                    )
                if trace_path.is_dir():
                    break
                time.sleep(2.5)
            exp = subprocess.run(
                [
                    "xcrun", "xctrace", "export",
                    "--input", str(trace_path),
                    "--xpath", '//trace-toc[1]/run[1]/data[1]/table[@schema="gpu-performance-state-intervals"]',
                    "--output", str(perf_xml),
                ],
                env=env, capture_output=True, text=True,
            )
            if exp.returncode == 0 and perf_xml.is_file():
                ps = r41.summarize_perfstate(perf_xml)
                print(f"  PerfState: {ps}", flush=True)
                m = re.search(r"medium\s+([\d.]+)%", ps, re.I)
                if m:
                    med_pcts.append(float(m.group(1)))
            shutil.rmtree(trace_path, ignore_errors=True)
            time.sleep(1.0)
            run_log = out_dir / f"run{idx}.log"
            r41.copy_from_device(env, devicectl_id, r41.REMOTE_LOG, run_log)
            s = parse_sponza_log(run_log)
            print(f"  Result: complete={s['complete']} ensures={s['ensures']} Base={s['base_ms']:.3f} GI={s['gi_ms']:.3f} Comp={s['comp_ms']:.3f} Total={s['gi_ms']+s['comp_ms']:.3f}ms ProbeMB={s['probe_mb']:.3f} Bricks={s['active_bricks']} Pages={s['alloc_pages']} Pending={s['pending_q']}", flush=True)
            run_stats.append(s)

        valid = [s for s in run_stats if s["gi_ms"] >= 0 and s["comp_ms"] >= 0]
        if valid:
            gi_med = st.median([s["gi_ms"] for s in valid])
            comp_med = st.median([s["comp_ms"] for s in valid])
            base_med = st.median([s["base_ms"] for s in valid])
            tot_med = gi_med + comp_med
            ens_sum = sum(s["ensures"] for s in run_stats)
            probe_mb = valid[0]["probe_mb"]
            bricks_info = f"{valid[0]['active_bricks']} / {valid[0]['alloc_pages']}p (Q={valid[0]['pending_q']})" if valid[0]["active_bricks"] >= 0 else "-"
            med_rng = f"{min(med_pcts):.1f}–{max(med_pcts):.1f}%" if med_pcts else "?"
            summary_rows.append((cfg, len(valid), ens_sum, med_rng, probe_mb, bricks_info, base_med, gi_med, comp_med, tot_med))

    out_name = f"pack6_sponza_ios_Med_summary{tag_sfx}.md" if args.tag else "spec0125_sponza_ios_Med_summary.md"
    out_md = PROJECT_DIR / "Saved" / out_name
    lines = [
        f"# Sponza Case 4 Active Glossy/Mirror iPhone 17 Pro Max Benchmark{tag_sfx} ({dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        "",
        "| Config | N | Ens | Med Lock | Probe VRAM | Bricks / Pages | BasePass | GI Compute | Composite | **Total GI** |",
        "| :--- | :---: | :---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: |",
    ]
    for cfg, n, ens, mr, pmb, bi, bm, gm, cm, tm in summary_rows:
        lines.append(f"| `{cfg}` | {n} | {ens} | {mr} | {pmb:.3f} MB | {bi} | {bm:.3f} ms | {gm:.3f} ms | {cm:.3f} ms | **{tm:.3f} ms** |")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines), flush=True)
    print(f"\nSaved summary: {out_md}", flush=True)


if __name__ == "__main__":
    main()

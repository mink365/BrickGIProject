#!/usr/bin/env python3
"""iOS A/B performance & visual quality test for FG Compute + Composite optimizations.

Tests the 3 new CVar toggles on top of Config H (100% native) or Config I (75%):
  - r.BrickGI.FastScalarPath    : Fused Gen+Reproj + Active-Probe Indirect + WaveReduce + Fused Filter+Mip
  - r.BrickGI.CompositeFastPath : Half-Res GatherRed 1-tap flat-region bilinear fast path
  - r.BrickGI.CompositeSkyCull  : Early-Z SkyCull on standalone TileComposite=0

Ablation cases:
  off       : FastScalarPath=0, CompositeFastPath=0, CompositeSkyCull=0 (baseline)
  fg_only   : FastScalarPath=1, CompositeFastPath=0, CompositeSkyCull=0
  comp_only : FastScalarPath=0, CompositeFastPath=1, CompositeSkyCull=1
  all_on    : FastScalarPath=1, CompositeFastPath=1, CompositeSkyCull=1 (default)

Usage:
  Scripts/test_fg_composite_opt_ios.py --quick                    # Fast smoke: off vs all_on (N=1)
  Scripts/test_fg_composite_opt_ios.py                            # Full 4-case ablation (N=3, Medium-locked)
  Scripts/test_fg_composite_opt_ios.py -n 5 --quality             # N=5 perf + off vs all_on screenshot MAE
  Scripts/test_fg_composite_opt_ios.py --base I                   # Test at 75% ScreenPercentage (Config I)
  Scripts/test_fg_composite_opt_ios.py --no-lock-medium           # Run via devicectl without xctrace
  Scripts/test_fg_composite_opt_ios.py --analyze-only             # Re-analyze existing logs & screenshots
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import pathlib
import re
import shutil
import statistics as st
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
VENV_PYTHON = pathlib.Path("/Users/ruikou/.venvs/brickgi/bin/python3")
REMOTE_BENCH_SHOTS = "Documents/BrickGIProject/Saved/Screenshots/BrickGI_Bench/MobileES31"

sys.path.insert(0, str(SCRIPT_DIR))
import rerun_sec41_ios as ios  # noqa: E402

CASE_TOGGLES: dict[str, str] = {
    "off":       "r.BrickGI.FastScalarPath=0,r.BrickGI.CompositeFastPath=0,r.BrickGI.CompositeSkyCull=0",
    "fg_only":   "r.BrickGI.FastScalarPath=1,r.BrickGI.CompositeFastPath=0,r.BrickGI.CompositeSkyCull=0",
    "comp_only": "r.BrickGI.FastScalarPath=0,r.BrickGI.CompositeFastPath=1,r.BrickGI.CompositeSkyCull=1",
    "all_on":    "r.BrickGI.FastScalarPath=1,r.BrickGI.CompositeFastPath=1,r.BrickGI.CompositeSkyCull=1",
}

MARKERS = [
    ("STEADY_STATE_RADIOSITY_OFF_QUARTER_RATE", "RadOff 1/4"),
    ("STEADY_STATE_RADIOSITY_ON_QUARTER_RATE",  "RadOn 1/4"),
    ("STEADY_STATE_RADIOSITY_ON_FULL_RATE",     "RadOn Full"),
    ("DYNAMIC_REVOXELIZE_ACTIVE",               "Dynamic"),
]

PASS_BUCKETS = [
    ("gi",        ("MobileBrickGI",)),
    ("fg",        ("BrickGI.FinalGather",)),
    ("gen_rep",   ("GenerateAndReprojectScreenProbes", "GenerateScreenProbes", "ReprojectScreenProbes", "SetupActiveProbeIndirectArgs")),
    ("trace",     ("TraceScreenProbesHDDA_Indirect", "TraceScreenProbesHDDA")),
    ("flt_mip",   ("FilterAndMipmapScreenProbes", "FilterScreenProbes", "BuildScreenProbeMipmap")),
    ("integrate", ("IntegrateAndDenoiseScreenProbes", "IntegrateScreenProbes", "TemporalDenoise")),
    ("comp",      ("BrickGIComposite_SkyCull", "BrickGIComposite")),
]


def py_for_imaging() -> str:
    return str(VENV_PYTHON) if VENV_PYTHON.is_file() else sys.executable


def parse_profilegpu_log(log_path: pathlib.Path) -> dict[str, dict[str, float]]:
    """Parse ProfileGPU snapshots with per-pass breakdown (incl ms for scopes, excl ms for leaf passes)."""
    out: dict[str, dict[str, float]] = {}
    cur: dict[str, float] | None = None
    leaf_keys = {"gen_rep", "trace", "flt_mip", "integrate"}

    for line in log_path.read_text(errors="ignore").splitlines():
        m = re.search(r"=== PROFILE_MARKER: ([A-Za-z0-9_]+) ===", line)
        if m:
            cur = {}
            out[m.group(1)] = cur
            continue
        if cur is None:
            continue

        fm = re.search(r"Frame Time\s*:\s*(\d+\.\d+)ms", line)
        if fm and "ft" not in cur:
            cur["ft"] = float(fm.group(1))
            continue

        if "LogRHI: Display:" not in line or " ms ┃" not in line:
            continue
        parts = line.split("┃")
        if len(parts) < 2:
            continue
        name = parts[-2].strip()
        ms = re.findall(r"(\d+\.\d+)\s*ms", line)
        if len(ms) < 2:
            continue
        excl_ms, incl_ms = float(ms[0]), float(ms[1])

        if name == "BasePass" and "bp" not in cur:
            cur["bp"] = incl_ms
            continue

        for key, names in PASS_BUCKETS:
            if name in names:
                if key in leaf_keys:
                    cur[key] = cur.get(key, 0.0) + excl_ms
                elif key not in cur:
                    cur[key] = incl_ms
                break
    return out


def avg_metric(runs: list[dict[str, dict[str, float]]], marker: str, key: str) -> float | None:
    vals = [r[marker][key] for r in runs if marker in r and key in r[marker]]
    return st.fmean(vals) if vals else None


def fmt_ms(v: float | None, digits: int = 3) -> str:
    return f"{v:.{digits}f}" if v is not None else "—"


def fmt_delta(v: float | None, base: float | None) -> str:
    if v is None or base is None or base <= 1e-6:
        return "—"
    diff = v - base
    pct = diff / base * 100.0
    return f"{diff:+.3f} ({pct:+.1f}%)"


def launch_and_pull_screenshots(
    env: dict[str, str],
    devicectl_id: str,
    cvars: str,
    out_dir: pathlib.Path,
    label: str,
) -> pathlib.Path:
    with tempfile.NamedTemporaryFile(prefix="uecommandline_", suffix=".txt", mode="w", encoding="utf-8", delete=False) as tf:
        tf.write(f"-BrickGIBench -dpcvars={cvars}")
        cmd_file = pathlib.Path(tf.name)
    try:
        ios.copy_to_device(env, devicectl_id, cmd_file, ios.REMOTE_CMDLINE)
    finally:
        cmd_file.unlink(missing_ok=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    launch_log = out_dir / "launch.log"
    print(f"[Quality:{label}] Launching {ios.BUNDLE_ID} with screenshots...", flush=True)
    with launch_log.open("w", encoding="utf-8") as llog:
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

    ios.copy_from_device(env, devicectl_id, ios.REMOTE_LOG, out_dir / "BrickGIProject.log")
    shots_dir = out_dir / "shots"
    if shots_dir.exists():
        shutil.rmtree(shots_dir)
    shots_dir.mkdir(parents=True, exist_ok=True)
    ios.copy_from_device(env, devicectl_id, REMOTE_BENCH_SHOTS, shots_dir)
    return shots_dir / "MobileES31" if (shots_dir / "MobileES31").is_dir() else shots_dir


def compare_screenshots(ref_dir: pathlib.Path, test_dir: pathlib.Path) -> str:
    code = r"""
import pathlib, sys
import numpy as np
from PIL import Image

ref_dir  = pathlib.Path(sys.argv[1])
test_dir = pathlib.Path(sys.argv[2])

def load(p):
    with Image.open(p) as im:
        return np.asarray(im.convert("RGB"), dtype=np.float32)

ref_pngs = sorted(ref_dir.glob("*.png"))
if not ref_pngs:
    print("No reference screenshots found.")
    sys.exit(0)

print("| 截图 | MAE (/255) | MAE (%) | MaxDiff (/255) | 状态 |")
print("| :--- | ---: | ---: | ---: | :---: |")
maes = []
for rp in ref_pngs:
    tp = test_dir / rp.name
    if not tp.is_file():
        print(f"| `{rp.name}` | — | — | — | MISSING |")
        continue
    diff = np.abs(load(tp) - load(rp))
    mae = float(diff.mean())
    mx  = float(diff.max())
    maes.append(mae)
    status = "OK" if mae < 2.0 else "CHECK"
    print(f"| `{rp.name}` | {mae:.3f} | {mae/2.55:.2f}% | {mx:.1f} | {status} |")
if maes:
    print(f"\nOverall Mean MAE (`all_on` vs `off`): **{np.mean(maes):.3f}/255** (max shot MAE={np.max(maes):.3f}/255)")
"""
    res = subprocess.run(
        [py_for_imaging(), "-c", code, str(ref_dir), str(test_dir)],
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def build_report(root_dir: pathlib.Path, cases: list[str], base_cfg: str, lock_medium: bool) -> str:
    parsed: dict[str, list[dict[str, dict[str, float]]]] = {}
    for c in cases:
        logs = sorted((root_dir / c).glob("run*.log"))
        if logs:
            parsed[c] = [parse_profilegpu_log(p) for p in logs]

    lines = [
        f"# FG Compute + Composite 优化 A/B 测试报告 ({dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        "",
        f"- Base Config: `{base_cfg}` | Lock Medium GPU: `{lock_medium}`",
        f"- Output Dir: `{root_dir}`",
        "",
    ]

    if not parsed:
        lines.append("未找到任何 `run*.log` 结果文件。")
        return "\n".join(lines) + "\n"

    # Summary table for primary steady-state (RadOn 1/4 Rate) + all markers
    for mk_id, mk_label in MARKERS:
        lines.append(f"## {mk_label} (`{mk_id}`)")
        lines.append("")
        lines.append("| Case | N | Frame | BasePass | MobileBrickGI | Δ GI vs off | FinalGather | Gen+Reproj | Trace | Filter+Mip | Integrate | Composite | Δ Comp vs off |")
        lines.append("| :--- | :-: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")

        base_runs = parsed.get("off")
        base_gi = avg_metric(base_runs, mk_id, "gi") if base_runs else None
        base_comp = avg_metric(base_runs, mk_id, "comp") if base_runs else None

        for c in cases:
            runs = parsed.get(c)
            if not runs:
                continue
            ft   = avg_metric(runs, mk_id, "ft")
            bp   = avg_metric(runs, mk_id, "bp")
            gi   = avg_metric(runs, mk_id, "gi")
            fg   = avg_metric(runs, mk_id, "fg")
            gr   = avg_metric(runs, mk_id, "gen_rep")
            tr   = avg_metric(runs, mk_id, "trace")
            fm   = avg_metric(runs, mk_id, "flt_mip")
            itg  = avg_metric(runs, mk_id, "integrate")
            comp = avg_metric(runs, mk_id, "comp")

            d_gi   = "baseline" if c == "off" else fmt_delta(gi, base_gi)
            d_comp = "baseline" if c == "off" else fmt_delta(comp, base_comp)
            lines.append(
                f"| `{c}` | {len(runs)} | {fmt_ms(ft, 2)} | {fmt_ms(bp)} | **{fmt_ms(gi)}** | {d_gi} | "
                f"{fmt_ms(fg)} | {fmt_ms(gr)} | {fmt_ms(tr)} | {fmt_ms(fm)} | {fmt_ms(itg)} | **{fmt_ms(comp)}** | {d_comp} |"
            )
        lines.append("")

    if lock_medium:
        lines.append("## GPU Performance State 校验")
        lines.append("")
        for c in cases:
            xmls = sorted((root_dir / c).glob("perfstate_*.xml"))
            if not xmls:
                continue
            states = "; ".join(f"{x.name}: {ios.summarize_perfstate(x)}" for x in xmls)
            lines.append(f"- `{c}`: {states}")
        lines.append("")

    # Screenshot comparison if present
    q_off = root_dir / "quality_off" / "shots"
    q_on  = root_dir / "quality_all_on" / "shots"
    if q_off.is_dir() and q_on.is_dir():
        ref_dir  = q_off / "MobileES31" if (q_off / "MobileES31").is_dir() else q_off
        test_dir = q_on / "MobileES31" if (q_on / "MobileES31").is_dir() else q_on
        lines.append("## 画质回归对比 (`all_on` vs `off`)")
        lines.append("")
        lines.append(compare_screenshots(ref_dir, test_dir))
        lines.append("")

    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description="iOS A/B test for FG Compute + Composite optimizations.")
    ap.add_argument("--base", default="H", choices=["H", "I", "E", "G"], help="Base config (default: H)")
    ap.add_argument(
        "--cases",
        nargs="+",
        default=["off", "fg_only", "comp_only", "all_on"],
        choices=list(CASE_TOGGLES.keys()),
        help="Ablation cases to run (default: off fg_only comp_only all_on)",
    )
    ap.add_argument("-n", "--runs", type=int, default=3, help="ProfileGPU repeats per case (default: 3)")
    ap.add_argument("--quick", action="store_true", help="Fast smoke test: --cases off all_on -n 1")
    ap.add_argument("--quality", action="store_true", help="Also run 4-zone screenshot MAE comparison (off vs all_on)")
    ap.add_argument("--cooldown", type=float, default=3.0, help="Seconds between runs (default: 3)")
    ap.add_argument("--device", default=os.environ.get("IOS_DEVICE_UDID", ""), help="Target iOS device UDID")
    ap.add_argument(
        "--lock-medium",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Lock GPU to Medium via xctrace (default: enabled)",
    )
    ap.add_argument("--template", type=pathlib.Path, default=ios.DEFAULT_TEMPLATE, help="Medium .tracetemplate path")
    ap.add_argument("--time-limit", type=int, default=90, help="xctrace --time-limit seconds (default: 90)")
    ap.add_argument("--keep-trace", action="store_true", help="Keep .trace bundles after exporting perfstate")
    ap.add_argument("--analyze-only", action="store_true", help="Skip device execution and rebuild report")
    args = ap.parse_args()

    if args.quick:
        args.cases = ["off", "all_on"]
        args.runs = 1

    suffix = "_Med" if args.lock_medium else ""
    root_dir = PROJECT_DIR / "Saved" / f"iPhone17ProMax_FGCompOpt_{args.base}{suffix}"
    base_cvars = ios.CONFIG_CVARS[args.base]

    if not args.analyze_only:
        template = args.template.expanduser().resolve()
        env = ios.build_env(args.lock_medium)
        if args.lock_medium and not template.exists():
            sys.exit(f"Error: Medium trace template not found at: {template}\nPass --template <path> or --no-lock-medium.")

        devicectl_id, xctrace_id, device_label = ios.detect_ios_device(env, args.device)
        print(f"Target iOS Device : {device_label} (devicectl={devicectl_id}, xctrace={xctrace_id})")
        print(f"Base Config       : {args.base}")
        print(f"Cases             : {' '.join(args.cases)} (N={args.runs} each)")
        print(f"Lock Medium GPU   : {args.lock_medium}")
        print(f"Quality A/B Shots : {args.quality}\n", flush=True)

        with tempfile.NamedTemporaryFile(prefix="uecommandline_", suffix=".txt", mode="w", encoding="utf-8", delete=False) as tf:
            cmdline_path = pathlib.Path(tf.name)

        try:
            for c in args.cases:
                out_dir = root_dir / c
                out_dir.mkdir(parents=True, exist_ok=True)
                extra = " -BrickGINoScreenshot" if args.lock_medium else ""
                cvars = f"{base_cvars},{CASE_TOGGLES[c]}"
                cmdline_path.write_text(f"-BrickGIBench{extra} -dpcvars={cvars}", encoding="utf-8")

                print("=" * 64)
                print(f"Case [{c}] ({CASE_TOGGLES[c]}) -> {out_dir}")
                print("=" * 64, flush=True)
                ios.copy_to_device(env, devicectl_id, cmdline_path, ios.REMOTE_CMDLINE)

                for i in range(1, args.runs + 1):
                    ios.run_single(
                        env=env,
                        devicectl_id=devicectl_id,
                        xctrace_id=xctrace_id,
                        cfg=f"{args.base}:{c}",
                        run_idx=i,
                        total_runs=args.runs,
                        out_dir=out_dir,
                        lock_medium=args.lock_medium,
                        template=template,
                        time_limit=args.time_limit,
                        keep_trace=args.keep_trace,
                    )
                    if i < args.runs and args.cooldown > 0:
                        time.sleep(args.cooldown)
        finally:
            cmdline_path.unlink(missing_ok=True)

        if args.quality:
            for qcase in ("off", "all_on"):
                cvars = f"{base_cvars},{CASE_TOGGLES[qcase]}"
                launch_and_pull_screenshots(env, devicectl_id, cvars, root_dir / f"quality_{qcase}", qcase)

    report = build_report(root_dir, args.cases, args.base, args.lock_medium)
    report_path = root_dir / "ab_summary.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print("\n" + report, flush=True)
    print(f"Saved report -> {report_path}")


if __name__ == "__main__":
    main()

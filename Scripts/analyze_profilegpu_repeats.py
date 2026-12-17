#!/Users/ruikou/.venvs/brickgi/bin/python3
"""N-round -BrickGIBench ProfileGPU statistics (same method as spec-007 section 4.3).

Per snapshot (one PROFILE_MARKER each): Frame Time, BasePass (untouched pass used as the clock probe),
HZB, MobileBrickGI incl ms + % of frame, BrickGIComposite incl ms, and whether LightingInjection is present.
A snapshot is DVFS_LOW when BasePass >= --dvfs-bp; "same-clock" GI = GI * target_bp / BasePass.

Usage:
  analyze_profilegpu_repeats.py --logs run1.log run2.log ... [--dvfs-bp 0.42] [--target-bp 0.315]
"""
import argparse
import pathlib
import re
import statistics as st

ORDER = ["STEADY_STATE_RADIOSITY_OFF_QUARTER_RATE", "STEADY_STATE_RADIOSITY_ON_QUARTER_RATE",
         "STEADY_STATE_RADIOSITY_ON_FULL_RATE", "DYNAMIC_REVOXELIZE_ACTIVE"]
SHORT = {"STEADY_STATE_RADIOSITY_OFF_QUARTER_RATE": "RadOff (1/4 Rate)",
         "STEADY_STATE_RADIOSITY_ON_QUARTER_RATE": "RadOn (1/4 Rate)",
         "STEADY_STATE_RADIOSITY_ON_FULL_RATE": "RadOn (Full Rate)",
         "DYNAMIC_REVOXELIZE_ACTIVE": "Dynamic Revoxelize"}


def parse(path):
    out, cur = {}, None
    for line in pathlib.Path(path).read_text(errors="ignore").splitlines():
        m = re.search(r"=== PROFILE_MARKER: ([A-Za-z0-9_]+) ===", line)
        if m:
            cur = {"ft": None, "bp": None, "hzb": None, "gi": None, "gi_pct": None, "comp": None, "hw": None, "light": False,
                   "ssao": None, "ao_ps": None}
            out[m.group(1)] = cur
            continue
        if not cur:
            continue
        fm = re.search(r"Frame Time\s*:\s*(\d+\.\d+)ms", line)
        if fm and cur["ft"] is None:
            cur["ft"] = float(fm.group(1))
        elif "LogRHI: Display:" in line and " ms ┃" in line:
            name = line.split("┃")[-2].strip()
            ms = re.findall(r"(\d+\.\d+)\s*ms", line)
            pct = re.findall(r"(\d+\.\d+)%", line)
            if len(ms) < 2:
                continue
            incl = float(ms[1])
            if name == "BasePass" and cur["bp"] is None:
                cur["bp"] = incl
            elif name == "HZB" and cur["hzb"] is None:
                cur["hzb"] = incl
            elif name == "MobileBrickGI" and cur["gi"] is None:
                cur["gi"] = incl
                cur["gi_pct"] = float(pct[1]) if len(pct) >= 2 else 0.0
            elif name.startswith("BrickGIComposite") and cur["comp"] is None:
                cur["comp"] = incl
            elif name == "ScreenSpace AO" and cur["ssao"] is None:
                cur["ssao"] = incl
            elif name.startswith("AmbientOcclusionPS") and cur["ao_ps"] is None:
                cur["ao_ps"] = float(ms[0])
            elif name == "HwVoxelize3AxisRaster" and cur["hw"] is None:
                cur["hw"] = float(ms[0])
            elif name == "BrickGI.LightingInjection":
                cur["light"] = True
    return out


def stats(v):
    return f"mean={st.fmean(v):.3f} med={st.median(v):.3f} std={st.stdev(v):.3f} [min={min(v):.3f}, max={max(v):.3f}]" if len(v) > 1 else f"mean={v[0]:.3f} (N=1)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", nargs="+", required=True)
    ap.add_argument("--dvfs-bp", type=float, default=0.42)
    ap.add_argument("--target-bp", type=float, default=0.315)
    args = ap.parse_args()
    runs = [parse(p) for p in args.logs]
    print(f"runs={len(runs)}  DVFS_LOW if BasePass>={args.dvfs_bp:.2f} ms  same-clock target BasePass={args.target_bp:.3f} ms")
    pooled = {"gi": [], "bp": [], "pct": [], "norm": [], "hi": [], "lo": 0, "ft": []}
    print()
    print("| 阶段 | 轮次 | Frame | BasePass | SSAO（参考） | AO PS excl | GI (`MobileBrickGI` incl) | GI 占整帧 | Composite | 判定 | 同频 GI |")
    print("| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: |")
    for mk in ORDER:
        rows = []
        for i, d in enumerate(runs, 1):
            x = d.get(mk)
            if not x or x["gi"] is None or x["bp"] is None:
                continue
            low = x["bp"] >= args.dvfs_bp
            norm = x["gi"] * args.target_bp / x["bp"]
            rows.append((x, low, norm))
            pooled["gi"].append(x["gi"]); pooled["bp"].append(x["bp"]); pooled["pct"].append(x["gi_pct"]); pooled["norm"].append(norm)
            pooled["ft"].append(x["ft"])
            if low:
                pooled["lo"] += 1
            else:
                pooled["hi"].append(x["gi"])
            comp = f"{x['comp']:.3f}" if x["comp"] is not None else "—"
            ssao = f"{x['ssao']:.3f}" if x["ssao"] is not None else "—"
            aops = f"{x['ao_ps']:.3f}" if x["ao_ps"] is not None else "—"
            print(f"| {SHORT[mk]} | {i} | {x['ft']:.2f} | {x['bp']:.3f} | {ssao} | {aops} | {x['gi']:.3f} | {x['gi_pct']:.1f}% | "
                  f"{comp} | {'DVFS_LOW' if low else 'HIGH_CLK'} | {norm:.3f} |")
        if not rows:
            continue
        gi = [x["gi"] for x, _, _ in rows]
        hi = [x["gi"] for x, low, _ in rows if not low]
        norm = [n for _, _, n in rows]
        ss = [x["ssao"] for x, _, _ in rows if x["ssao"] is not None]
        ss_txt = f"{st.fmean(ss):.3f}" if ss else "—"
        print(f"| **{SHORT[mk]} 汇总** | N={len(rows)} | {st.fmean([x['ft'] for x, _, _ in rows]):.2f} | {st.fmean([x['bp'] for x, _, _ in rows]):.3f} "
              f"({sum(1 for _, low, _ in rows if low)} 低频) | {ss_txt} | — | {st.fmean(gi):.3f} ± {st.stdev(gi) if len(gi) > 1 else 0:.3f} "
              f"[{min(gi):.3f}, {max(gi):.3f}] | {st.fmean([x['gi_pct'] for x, _, _ in rows]):.1f}% | — | — | "
              f"{st.fmean(norm):.3f} / {st.median(norm):.3f} |")
        print(f"| **{SHORT[mk]} 仅高频** | N={len(hi)} | — | — | {st.fmean(hi):.3f} / {st.median(hi):.3f} "
              f"[{min(hi):.3f}, {max(hi):.3f}] | — | — | — | — |" if hi else f"| **{SHORT[mk]} 仅高频** | N=0 | — | — | — | — | — | — | — |")
    print()
    print("| 全部快照汇总 | 原始 GI 均值 / 中位 | 整帧均值 | BasePass 均值 | 低频次数 | 仅高频 GI 均值 / 中位 | GI 占整帧 | 同频 GI 均值 / 中位 |")
    print("| :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: |")
    hi = [v for v in pooled["hi"] if v is not None]
    print(f"| N={len(pooled['gi'])} | {st.fmean(pooled['gi']):.3f} / {st.median(pooled['gi']):.3f} | {st.fmean(pooled['ft']):.2f} | {st.fmean(pooled['bp']):.3f} | "
          f"{pooled['lo']}/{len(pooled['gi'])} | {st.fmean(hi):.3f} / {st.median(hi):.3f} | {st.fmean(pooled['pct']):.1f}% | "
          f"{st.fmean(pooled['norm']):.3f} / {st.median(pooled['norm']):.3f} |")
    last = pathlib.Path(args.logs[-1]).read_text(errors="ignore")
    for pat, label in [(r"Screen Probe History\s*:\s*([\d.]+ MB) \(View (\d+x\d+), ProbeGrid (\d+x\d+)", "Probe 历史显存"),
                       (r"Core 9 Textures Total\s*:\s*([\d.]+ MB)", "Core 9 纹理"),
                       (r"VoxelRT Core Net VRAM\s*:\s*([\d.]+ MB)", "VoxelRT 净显存")]:
        m = re.findall(pat, last)
        if m:
            print(f"{label}: {m[-1]}")
    hw = [d[ORDER[3]]["hw"] for d in runs if ORDER[3] in d and d[ORDER[3]]["hw"] is not None]
    if hw:
        print(f"HwVox 光栅化单 Pass: {st.fmean(hw):.3f} ms ([{min(hw):.3f}, {max(hw):.3f}], N={len(hw)})")


if __name__ == "__main__":
    main()

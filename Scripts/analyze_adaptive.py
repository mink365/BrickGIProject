"""Spec 005 Mobile-Friendly Lumen Adaptive Screen Probes A/B analyzer.

Usage (from project root):
    python Scripts/analyze_adaptive.py [--assets]
"""
import re
import sys
from pathlib import Path
import numpy as np
from PIL import Image

import analyze_brixelab as ab

ROOT = Path(__file__).resolve().parents[1]
LOGS = {
    "MobileES31": ROOT / "Saved/Logs/BrickGI_AdaptiveAB_ES31.log",
    "DesktopSM6": ROOT / "Saved/Logs/BrickGI_AdaptiveAB_SM6.log",
}
SHOTS = ROOT / "Saved/Screenshots/BrickGI_AdaptiveAB"
ASSET_DIR = ROOT / "specs/005-lumen-adaptive-probes/assets"
MODES = ["A0_ScalarBase", "A1_ScalarAdapt", "A2_StochNoAdapt", "A3_StochAdapt", "A4_StochAdaptHalf"]
ADAPTIVE_PASSES = ["AdaptiveProbeMark", "AdaptiveProbeSpawn", "SetupAdaptiveProbeIndirectArgs"]
ALL_PASSES = [
    "GenerateScreenProbes",
    "AdaptiveProbeMark", "AdaptiveProbeSpawn", "SetupAdaptiveProbeIndirectArgs",
    "ReprojectScreenProbes", "OctaReproject",
    "TraceScreenProbesHDDA",
    "OctaFilter", "FilterScreenProbes",
    "IntegrateScreenProbes", "TemporalDenoise", "BrickGIComposite",
]
FULL_FG_PASSES = [
    "GenerateScreenProbes",
    "AdaptiveProbeMark", "AdaptiveProbeSpawn", "SetupAdaptiveProbeIndirectArgs",
    "ReprojectScreenProbes", "OctaReproject",
    "TraceScreenProbesHDDA",
    "OctaFilter", "FilterScreenProbes", "BuildScreenProbeMipmap",
    "IntegrateScreenProbes", "TemporalDenoise", "BrickGIComposite",
]

# Top ceiling strip ROI in Zone 1 (where O2_Stoch without Adaptive showed 16px blocks)
CEILING_STRIP_ROI = (slice(0, 20), slice(220, 1060))


def load(platform, name):
    return np.asarray(Image.open(SHOTS / platform / (name + ".png")).convert("RGB"), dtype=np.float64)


def parse_adaptive_log(log_path):
    """Parse ProfileGPU passes (including Spec 005 adaptive passes) and BrickGI.DumpStats VRAM."""
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    prof = {}
    stats = {}
    cur_marker = None
    cur_stats = None
    pass_re = re.compile(r"([0-9.]+)%?\s+([0-9.]+)ms\s+([A-Za-z0-9_.]+)")
    # UE ProfileGPU format: "  0.2%  0.004ms  AdaptiveProbeMark ..." or "1.4% 0.014ms  IntegrateScreenProbes ..."
    for line in text.splitlines():
        m = re.search(r"=== BRIXEL_MARKER: ([A-Za-z0-9_]+)_S(\d+) ===", line)
        if m:
            cur_marker = m.group(1)
            prof.setdefault(cur_marker, {})
            continue
        ms = re.search(r"=== BRIXEL_STATS: ([A-Za-z0-9_]+) ===", line)
        if ms:
            cur_stats = ms.group(1)
            continue
        if cur_stats and "Screen Probe History" in line:
            stats[cur_stats] = line.strip()
            cur_stats = None
            continue
        if cur_marker:
            # Match standard UE ProfileGPU exclusive timing lines (same as analyze_brixelab)
            pm = re.search(r"([0-9.]+)%\s+([0-9.]+)ms\s+([A-Za-z0-9_]+)\s+\d+\s+draws", line)
            if not pm:
                pm = re.search(r"([0-9.]+)%\s+([0-9.]+)ms\s+([A-Za-z0-9_]+)\s*$", line)
            if pm:
                excl = float(pm.group(2))
                pname = pm.group(3)
                if pname in FULL_FG_PASSES or pname == "BrickGI.FinalGather":
                    prof[cur_marker].setdefault(pname, []).append(excl)
    return prof, stats


def ceiling_blockiness(img):
    """Horizontal blockiness metric on narrow top ceiling strip:
    compares mean |diff| across 16px probe boundaries (x % 16 == 0) vs interior pixels."""
    roi = img[CEILING_STRIP_ROI].mean(axis=2)  # luma
    diffs = np.abs(np.diff(roi, axis=1))
    # global x of diff[:, j] is 220 + j -> boundary when (220 + j + 1) % 16 == 0
    xs = np.arange(220, 1059)
    bmask = ((xs + 1) % 16) == 0
    b_mean = float(diffs[:, bmask].mean())
    i_mean = float(diffs[:, ~bmask].mean())
    return b_mean, i_mean, (b_mean / max(i_mean, 1e-5))


def run():
    for platform, log in LOGS.items():
        if not log.exists():
            print("!! missing log", log)
            continue
        # Reuse analyze_brixelab parser as primary (handles exact UE5 ProfileGPU formatting) + custom stats
        prof_ab, _ = ab.parse_log(log)
        prof_custom, stats = parse_adaptive_log(log)
        # Merge custom passes (AdaptiveProbe*, Generate*, Reproject*, Filter*, Build*) into prof_ab
        for mk, pdict in prof_custom.items():
            prof_ab.setdefault(mk, {})
            for pname, vals in pdict.items():
                if pname not in prof_ab[mk]:
                    prof_ab[mk][pname] = {"excl": vals}

        print("\n######## %s ########" % platform)
        if stats:
            print("\n## VRAM (BrickGI.DumpStats)")
            for tag in MODES:
                if tag in stats:
                    m = re.search(r"Screen Probe History\s*:\s*([0-9.]+)\s*MB\s*\(([^)]+)\)", stats[tag])
                    if m:
                        print("| %s | `%s MB` | %s |" % (tag, m.group(1), m.group(2)))
                    else:
                        print("| %s | %s |" % (tag, stats[tag]))

        for zone in ["Z1", "Z4"]:
            print("\n## ProfileGPU %s (median of 3 [raw], delta vs A2_StochNoAdapt)" % zone)
            print("| Pass | " + " | ".join(MODES) + " |")
            print("| :--- | " + " | ".join([":---"] * len(MODES)) + " |")
            for name in ALL_PASSES:
                row = ["| `%s` |" % name]
                ref = prof_ab.get("%s_A2_StochNoAdapt" % zone, {}).get(name)
                ref_m = ab.med(ref["excl"]) if ref and len(ref["excl"]) >= 3 else None
                for tag in MODES:
                    b = prof_ab.get("%s_%s" % (zone, tag), {}).get(name)
                    if not b or len(b["excl"]) < 3:
                        row.append(" — |")
                        continue
                    m = ab.med(b["excl"])
                    delta = "" if (ref_m in (None, 0) or tag not in ("A3_StochAdapt", "A4_StochAdaptHalf")) else " (**%+.1f%%**)" % ((m - ref_m) / ref_m * 100.0)
                    row.append(" %s%s |" % (ab.fmt(b["excl"]), delta))
                print("".join(row))

            for label, plist in [
                ("Adaptive Overhead (3 Pass)", ADAPTIVE_PASSES),
                ("Trace + Octa/Filter + Post", ["OctaReproject", "TraceScreenProbesHDDA", "OctaFilter", "IntegrateScreenProbes", "TemporalDenoise", "BrickGIComposite"]),
                ("Full FinalGather (All Passes)", FULL_FG_PASSES),
            ]:
                row = ["| **%s** |" % label]
                vals = {}
                for tag in MODES:
                    s = 0.0
                    present = 0
                    for pname in plist:
                        b = prof_ab.get("%s_%s" % (zone, tag), {}).get(pname)
                        if b and len(b["excl"]) >= 3:
                            s += ab.med(b["excl"])
                            present += 1
                    if present > 0:
                        vals[tag] = s
                ref_v = vals.get("A2_StochNoAdapt")
                base_v = vals.get("A0_ScalarBase")
                for tag in MODES:
                    if tag not in vals:
                        row.append(" — |")
                        continue
                    v = vals[tag]
                    extra = ""
                    if label != "Adaptive Overhead (3 Pass)":
                        if tag == "A1_ScalarAdapt" and base_v:
                            extra = " (%+.1f%% vs A0)" % ((v - base_v) / base_v * 100.0)
                        elif tag in ("A3_StochAdapt", "A4_StochAdaptHalf") and ref_v:
                            extra = " (**%+.1f%%** vs A2)" % ((v - ref_v) / ref_v * 100.0)
                    row.append(" `%.3f`%s |" % (v, extra))
                print("".join(row))

        print("\n## Image parity (DebugView 0 Final)")
        pairs = [
            ("A1_ScalarAdapt vs A0_ScalarBase (Z1)", "A0_ScalarBase_Z1_Final", "A1_ScalarAdapt_Z1_Final"),
            ("A2_StochNoAdapt vs A0_ScalarBase (Z1)", "A0_ScalarBase_Z1_Final", "A2_StochNoAdapt_Z1_Final"),
            ("A3_StochAdapt vs A0_ScalarBase (Z1)", "A0_ScalarBase_Z1_Final", "A3_StochAdapt_Z1_Final"),
            ("A3_StochAdapt vs A2_StochNoAdapt (Z1)", "A2_StochNoAdapt_Z1_Final", "A3_StochAdapt_Z1_Final"),
            ("A4_StochAdaptHalf vs A0_ScalarBase (Z1)", "A0_ScalarBase_Z1_Final", "A4_StochAdaptHalf_Z1_Final"),
            ("A1_ScalarAdapt vs A0_ScalarBase (Z4)", "A0_ScalarBase_Z4_Final", "A1_ScalarAdapt_Z4_Final"),
            ("A3_StochAdapt vs A2_StochNoAdapt (Z4)", "A2_StochNoAdapt_Z4_Final", "A3_StochAdapt_Z4_Final"),
            ("A4_StochAdaptHalf vs A0_ScalarBase (Z4)", "A0_ScalarBase_Z4_Final", "A4_StochAdaptHalf_Z4_Final"),
        ]
        for label, a, b in pairs:
            s = ab.diff_stats(load(platform, a), load(platform, b))
            print("| %s | MAE %.3f (%s) | RMSE %.3f | P99 %.1f | Pmax %.0f |" % (
                label, s["mae"], ab.pct(s["mae"]), s["rmse"], s["p99"], s["pmax"]))

        print("\n## Z1 Top Ceiling Strip 16px Blockiness (Z1_Indirect, lower boundary/interior ratio = smoother)")
        for tag in MODES:
            b, i, r = ceiling_blockiness(load(platform, "%s_Z1_Indirect" % tag))
            print("| %s | 16px-edge |dL| %.3f | interior |dL| %.3f | **ratio %.2fx** |" % (tag, b, i, r))

        print("\n## Flat-wall brightness (Z1 Indirect, mean RGB)")
        for reg, (sy, sx) in ab.FLAT_REGIONS.items():
            row = ["| %s |" % reg]
            for tag in MODES:
                im = load(platform, "%s_Z1_Indirect" % tag)[sy, sx].mean(axis=(0, 1))
                row.append(" [%.1f, %.1f, %.1f] |" % (im[0], im[1], im[2]))
            print("".join(row))

        print("\n## Temporal stability (DebugView 1, 8 consecutive frames)")
        for tag in ["A3_StochAdapt", "A4_StochAdaptHalf"]:
            t = [load(platform, "%s_Stab_T%d" % (tag, i)) for i in range(8)]
            consec = [ab.diff_stats(t[i - 1], t[i])["mae"] for i in range(1, 8)]
            vs0 = max(ab.diff_stats(t[0], t[i])["mae"] for i in range(1, 8))
            print("| %s | consec MAE: %s | max vs T0: %.4f |" % (
                tag, ", ".join("%.4f" % c for c in consec), vs0))

        print("\n## Curved sphere directional detail (Indirect, common mask)")
        imgs = [load(platform, "%s_Curved_Indirect" % tag) for tag in MODES]
        for tag, m in zip(MODES, ab.curved_metrics(imgs)):
            print("| %s | %d px | left %+.2f | right %+.2f | sep %.2f | rough %.3f |" % (
                tag, m["pixels"], m["left"], m["right"], m["sep"], m["rough"]))

        print("\n## Sub-probe (+/-45 deg) relief directional contrast (Relief_Final & Relief_Indirect)")
        for suffix in ["Relief_Final", "Relief_Indirect"]:
            print("### %s" % suffix)
            for tag in MODES:
                roi = load(platform, "%s_%s" % (tag, suffix))[ab.RELIEF_ROI]
                rg_col = (roi[..., 0] - roi[..., 1]).mean(axis=0)
                k = 21
                smooth = np.convolve(np.pad(rg_col, k // 2, mode="edge"), np.ones(k) / k, mode="valid")
                osc = rg_col - smooth
                p90, p10 = np.percentile(osc, 90), np.percentile(osc, 10)
                print("| %s | mean luma %.1f | detrended R-G std %.2f | P90-P10 %.2f |" % (
                    tag, float(roi.mean()), float(osc.std()), p90 - p10))

        for tag in ["A3_StochAdapt", "A4_StochAdaptHalf"]:
            z2 = load(platform, "%s_Z2_AntiLeak" % tag).mean(axis=(0, 1))
            print("\n## Zone 2 thin-wall dark room: %s = [%.2f, %.2f, %.2f]" % (tag, z2[0], z2[1], z2[2]))


def export_assets():
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    picks = [
        ("MobileES31", "A0_ScalarBase_Z1_Final", "es31_a0_scalar_base_z1.png"),
        ("MobileES31", "A2_StochNoAdapt_Z1_Final", "es31_a2_stoch_noadapt_z1.png"),
        ("MobileES31", "A3_StochAdapt_Z1_Final", "es31_a3_stoch_adapt_z1.png"),
        ("MobileES31", "A4_StochAdaptHalf_Z1_Final", "es31_a4_stoch_adapthalf_z1.png"),
        ("MobileES31", "A2_StochNoAdapt_Z1_Indirect", "es31_a2_stoch_noadapt_z1_indir.png"),
        ("MobileES31", "A3_StochAdapt_Z1_Indirect", "es31_a3_stoch_adapt_z1_indir.png"),
        ("MobileES31", "A0_ScalarBase_Relief_Final", "es31_a0_scalar_base_relief.png"),
        ("MobileES31", "A1_ScalarAdapt_Relief_Final", "es31_a1_scalar_adapt_relief.png"),
        ("MobileES31", "A2_StochNoAdapt_Relief_Final", "es31_a2_stoch_noadapt_relief.png"),
        ("MobileES31", "A3_StochAdapt_Relief_Final", "es31_a3_stoch_adapt_relief.png"),
        ("MobileES31", "A4_StochAdaptHalf_Relief_Final", "es31_a4_stoch_adapthalf_relief.png"),
        ("MobileES31", "A2_StochNoAdapt_Z4_Final", "es31_a2_stoch_noadapt_z4.png"),
        ("MobileES31", "A3_StochAdapt_Z4_Final", "es31_a3_stoch_adapt_z4.png"),
        ("MobileES31", "A3_StochAdapt_Z2_AntiLeak", "es31_a3_stoch_adapt_z2_antileak.png"),
        ("DesktopSM6", "A3_StochAdapt_Z1_Final", "sm6_a3_stoch_adapt_z1.png"),
        ("DesktopSM6", "A3_StochAdapt_Relief_Final", "sm6_a3_stoch_adapt_relief.png"),
    ]
    for platform, src_name, dst_name in picks:
        src = SHOTS / platform / (src_name + ".png")
        if src.exists():
            Image.open(src).save(ASSET_DIR / dst_name)
    print("\nExported %d assets -> %s" % (len(picks), ASSET_DIR))


if __name__ == "__main__":
    run()
    if "--assets" in sys.argv:
        export_assets()

"""Spec 004 Lumen-inspired Octa optimization A/B analyzer (SH3-preconv + Stochastic 1-probe).

Usage (from project root):
    python Scripts/analyze_octa_opt.py [--assets]
"""
import sys
from pathlib import Path
import numpy as np
from PIL import Image

import analyze_brixelab as ab

ROOT = Path(__file__).resolve().parents[1]
LOGS = {
    "MobileES31": ROOT / "Saved/Logs/BrickGI_OctaOptAB_ES31.log",
    "DesktopSM6": ROOT / "Saved/Logs/BrickGI_OctaOptAB_SM6.log",
}
SHOTS = ROOT / "Saved/Screenshots/BrickGI_OctaOptAB"
ASSET_DIR = ROOT / "specs/004-octa-directional-probes/assets"
MODES = ["M0_Base", "O0_OctaV2", "O1_SHConv", "O2_Stoch", "O3_BothFull", "O4_BothHalf"]
DETAIL_MODES = ["M0_Base", "O0_OctaV2", "O1_SHConv", "O3_BothFull", "O4_BothHalf"]
PASSES = [
    "OctaReproject", "TraceScreenProbesHDDA", "OctaFilter",
    "IntegrateScreenProbes", "TemporalDenoise", "BrickGIComposite",
]


def load(platform, name):
    return np.asarray(Image.open(SHOTS / platform / (name + ".png")).convert("RGB"), dtype=np.float64)


def run():
    for platform, log in LOGS.items():
        if not log.exists():
            print("!! missing log", log)
            continue
        prof, _ = ab.parse_log(log)
        print("\n######## %s ########" % platform)
        for zone in ["Z1", "Z4"]:
            print("\n## ProfileGPU %s (median of 3 [raw], delta vs O0_OctaV2)" % zone)
            print("| Pass | " + " | ".join(MODES) + " |")
            print("| :--- | " + " | ".join([":---"] * len(MODES)) + " |")
            for name in PASSES:
                row = ["| `%s` |" % name]
                ref = prof.get("%s_O0_OctaV2" % zone, {}).get(name)
                ref_m = ab.med(ref["excl"]) if ref and len(ref["excl"]) >= 3 else None
                for tag in MODES:
                    b = prof.get("%s_%s" % (zone, tag), {}).get(name)
                    if not b or len(b["excl"]) < 3:
                        row.append(" — |")
                        continue
                    m = ab.med(b["excl"])
                    delta = "" if (ref_m in (None, 0) or tag in ("M0_Base", "O0_OctaV2")) else " (**%+.1f%%**)" % ((m - ref_m) / ref_m * 100.0)
                    row.append(" %s%s |" % (ab.fmt(b["excl"]), delta))
                print("".join(row))
            # Trace + Full Post Chain (total Octa-affected cost)
            for label, plist in [
                ("Integrate+Denoise", ["IntegrateScreenProbes", "TemporalDenoise"]),
                ("Full Post Chain (5 Pass)", ab.POST_CHAIN_PASSES),
                ("Trace + Full Post Chain", ["TraceScreenProbesHDDA"] + ab.POST_CHAIN_PASSES),
            ]:
                row = ["| **%s** |" % label]
                vals = {}
                for tag in MODES:
                    s = 0.0
                    ok = True
                    for pname in plist:
                        b = prof.get("%s_%s" % (zone, tag), {}).get(pname)
                        if pname in ("OctaReproject", "OctaFilter"):
                            if b and len(b["excl"]) >= 3:
                                s += ab.med(b["excl"])
                        else:
                            if not b or len(b["excl"]) < 3:
                                ok = False
                                break
                            s += ab.med(b["excl"])
                    if ok:
                        vals[tag] = s
                ref_v = vals.get("O0_OctaV2")
                base_v = vals.get("M0_Base")
                for tag in MODES:
                    if tag not in vals:
                        row.append(" n/a |")
                        continue
                    v = vals[tag]
                    extra = ""
                    if tag == "O0_OctaV2" and base_v:
                        extra = " (%+.1f%% vs Base)" % ((v - base_v) / base_v * 100.0)
                    elif tag not in ("M0_Base", "O0_OctaV2") and ref_v:
                        extra = " (**%+.1f%%** vs V2)" % ((v - ref_v) / ref_v * 100.0)
                    row.append(" `%.3f`%s |" % (v, extra))
                print("".join(row))

        print("\n## Image parity vs M0_Base and vs O0_OctaV2 (DebugView 0 Final)")
        pairs = [
            ("O0_OctaV2 vs Base (Z1)", "M0_Base_Z1_Final", "O0_OctaV2_Z1_Final"),
            ("O1_SHConv vs Base (Z1)", "M0_Base_Z1_Final", "O1_SHConv_Z1_Final"),
            ("O1_SHConv vs O0_OctaV2 (Z1)", "O0_OctaV2_Z1_Final", "O1_SHConv_Z1_Final"),
            ("O2_Stoch vs Base (Z1)", "M0_Base_Z1_Final", "O2_Stoch_Z1_Final"),
            ("O2_Stoch vs O0_OctaV2 (Z1)", "O0_OctaV2_Z1_Final", "O2_Stoch_Z1_Final"),
            ("O3_BothFull vs Base (Z1)", "M0_Base_Z1_Final", "O3_BothFull_Z1_Final"),
            ("O4_BothHalf vs Base (Z1)", "M0_Base_Z1_Final", "O4_BothHalf_Z1_Final"),
            ("O0_OctaV2 vs Base (Z4)", "M0_Base_Z4_Final", "O0_OctaV2_Z4_Final"),
            ("O1_SHConv vs Base (Z4)", "M0_Base_Z4_Final", "O1_SHConv_Z4_Final"),
            ("O2_Stoch vs Base (Z4)", "M0_Base_Z4_Final", "O2_Stoch_Z4_Final"),
            ("O3_BothFull vs Base (Z4)", "M0_Base_Z4_Final", "O3_BothFull_Z4_Final"),
            ("O4_BothHalf vs Base (Z4)", "M0_Base_Z4_Final", "O4_BothHalf_Z4_Final"),
        ]
        for label, a, b in pairs:
            s = ab.diff_stats(load(platform, a), load(platform, b))
            print("| %s | MAE %.3f (%s) | RMSE %.3f | P99 %.1f | Pmax %.0f |" % (
                label, s["mae"], ab.pct(s["mae"]), s["rmse"], s["p99"], s["pmax"]))

        print("\n## Flat-wall brightness (Z1 Indirect, mean RGB)")
        for reg, (sy, sx) in ab.FLAT_REGIONS.items():
            row = ["| %s |" % reg]
            for tag in ["M0_Base", "O0_OctaV2", "O1_SHConv", "O2_Stoch", "O3_BothFull"]:
                im = load(platform, "%s_Z1_Indirect" % tag)[sy, sx].mean(axis=(0, 1))
                row.append(" [%.1f, %.1f, %.1f] |" % (im[0], im[1], im[2]))
            print("".join(row))

        print("\n## Temporal stability (DebugView 1, 8 consecutive frames)")
        for tag in ["O2_Stoch", "O4_BothHalf"]:
            t = [load(platform, "%s_Stab_T%d" % (tag, i)) for i in range(8)]
            consec = [ab.diff_stats(t[i - 1], t[i])["mae"] for i in range(1, 8)]
            vs0 = max(ab.diff_stats(t[0], t[i])["mae"] for i in range(1, 8))
            print("| %s | consec MAE: %s | max vs T0: %.4f |" % (
                tag, ", ".join("%.4f" % c for c in consec), vs0))

        print("\n## Curved sphere directional detail (Indirect, common mask)")
        imgs = [load(platform, "%s_Curved_Indirect" % tag) for tag in DETAIL_MODES]
        for tag, m in zip(DETAIL_MODES, ab.curved_metrics(imgs)):
            print("| %s | %d px | left %+.2f | right %+.2f | sep %.2f | rough %.3f |" % (
                tag, m["pixels"], m["left"], m["right"], m["sep"], m["rough"]))

        print("\n## Sub-probe (+/-45 deg) relief directional contrast (Relief_Final)")
        for tag in DETAIL_MODES:
            roi = load(platform, "%s_Relief_Final" % tag)[ab.RELIEF_ROI]
            rg_col = (roi[..., 0] - roi[..., 1]).mean(axis=0)
            k = 21
            smooth = np.convolve(np.pad(rg_col, k // 2, mode="edge"), np.ones(k) / k, mode="valid")
            osc = rg_col - smooth
            p90, p10 = np.percentile(osc, 90), np.percentile(osc, 10)
            print("| %s | mean luma %.1f | detrended R-G std %.2f | P90-P10 %.2f |" % (
                tag, float(roi.mean()), float(osc.std()), p90 - p10))

        z2 = load(platform, "O4_BothHalf_Z2_AntiLeak").mean(axis=(0, 1))
        print("\n## Zone 2 thin-wall dark room: O4_BothHalf = [%.2f, %.2f, %.2f]" % (z2[0], z2[1], z2[2]))


def export_assets():
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    for platform, prefix in [("MobileES31", "ES31"), ("DesktopSM6", "SM6")]:
        for name in ["O1_SHConv_Z1_Final", "O2_Stoch_Z1_Final", "O3_BothFull_Z1_Final", "O4_BothHalf_Z1_Final",
                     "O1_SHConv_Curved_Indirect", "O3_BothFull_Curved_Indirect", "O4_BothHalf_Curved_Indirect",
                     "O3_BothFull_Relief_Final", "O4_BothHalf_Relief_Final"]:
            src = SHOTS / platform / (name + ".png")
            if src.exists():
                Image.open(src).save(ASSET_DIR / ("%s_%s.png" % (prefix, name)))
    print("OctaOpt assets exported to", ASSET_DIR)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if "--assets" in sys.argv:
        export_assets()
    run()

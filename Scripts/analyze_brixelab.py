"""Brixelizer / Octa A/B analyzer (Spec 003 and Spec 004).

Parses the A/B logs (ProfileGPU tables + VRAM markers) and the matching screenshots,
then prints the quantitative tables used by the experiment reports.

Usage (from project root):
    python Scripts/analyze_brixelab.py                    # Spec 003 Brixelizer L1 SH suite
    python Scripts/analyze_brixelab.py --suite octa       # Spec 004 Octa suite
    python Scripts/analyze_brixelab.py --assets [--suite octa]
    python Scripts/analyze_brixelab.py --sh-check
"""
import re
import statistics
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]

# Two suites share the same harness sequence and log markers; they only differ in which directional
# probe mode the "M1 / M3" configurations enable and where their outputs live.
SUITES = {
    "brixel": dict(  # Spec 003: M1/M3 = L1 SH
        logs="BrickGI_BrixelAB", shots="BrickGI_BrixelAB", m1="M1_L1SH", m3="M3_FullOpt",
        assets="specs/003-brixelizer-l1sh-halfres/assets", directional="L1SH"),
    "octa": dict(  # Spec 004: M1/M3 = direction-level octa atlas
        logs="BrickGI_OctaAB", shots="BrickGI_OctaAB", m1="M1_Octa", m3="M3_OctaHalf",
        assets="specs/004-octa-directional-probes/assets", directional="Octa"),
}
LOGS = {}
SHOTS = None
MODES = []
M1 = M3 = ""
ASSET_DIR = None
DIRECTIONAL = ""


def configure(suite):
    global LOGS, SHOTS, MODES, M1, M3, ASSET_DIR, DIRECTIONAL
    s = SUITES[suite]
    LOGS = {"MobileES31": ROOT / "Saved/Logs" / (s["logs"] + "_ES31.log"),
            "DesktopSM6": ROOT / "Saved/Logs" / (s["logs"] + "_SM6.log")}
    SHOTS = ROOT / "Saved/Screenshots" / s["shots"]
    M1, M3 = s["m1"], s["m3"]
    MODES = ["M0_Base", M1, "M2_Half", M3]
    ASSET_DIR = ROOT / s["assets"]
    DIRECTIONAL = s["directional"]
SPHERE_ROI = (slice(85, 515), slice(520, 762))  # sphere between the two cylinders
FLAT_REGIONS = {  # Z1 Cornell box flat surfaces (y, x)
    "back wall": (slice(60, 250), slice(300, 980)),
    "floor": (slice(640, 710), slice(300, 980)),
    "red wall": (slice(100, 480), slice(0, 150)),
    "green wall": (slice(100, 480), slice(1130, 1270)),
}
Z1_PASSES = [
    "GenerateScreenProbes", "ReprojectScreenProbes", "OctaReproject",
    "TraceScreenProbesHDDA", "OctaFilter",
    "FilterScreenProbes", "BuildScreenProbeMipmap", "IntegrateScreenProbes",
    "TemporalDenoise", "BrickGIComposite", "BrickDirectLighting", "BrickRadiosity",
    "MobileBrickGI",
]
POST_CHAIN_PASSES = [
    "OctaReproject", "OctaFilter", "IntegrateScreenProbes",
    "TemporalDenoise", "BrickGIComposite",
]
RELIEF_ROI = (slice(160, 560), slice(430, 850))  # central ~30 sub-probe +/-45 deg facets

SEP = r"[\u2502\u2503]"  # light / heavy vertical box-drawing separators used by ProfileGPU
ROW = re.compile(
    SEP + r"\s+(\d+)\s*" + SEP + r"\s+(\d+)\s*" + SEP + r"\s+(\d+)\s*" + SEP + r"\s+(\d+)\s*" + SEP +
    r"\s*(?:([\d.]+)%)?[\s\u2500-\u259f]*([\d.]+) ms\s*" + SEP +
    r"\s+(\d+)\s*" + SEP + r"\s+(\d+)\s*" + SEP + r"\s+(\d+)\s*" + SEP + r"\s+(\d+)\s*" + SEP +
    r"\s*(?:([\d.]+)%)?[\s\u2500-\u259f]*([\d.]+) ms\s*" + SEP + r"\s*(.*?)\s*$"
)
MARKER = re.compile(r"=== BRIXEL_MARKER: (\S+)_S(\d) ===")
NAME_TRIM = " \t" + "".join(chr(c) for c in range(0x2500, 0x25A0))  # box-drawing + block element padding
VRAM_MARKER = re.compile(r"=== BRIXEL_VRAM_MARKER: (\S+) ===")
VRAM_LINE = re.compile(r"Screen Probe History\s*:\s*([\d.]+) MB \(View (\d+x\d+), ProbeGrid (\d+x\d+), HalfRes=(\d), L1SH=(\d)(?:, Octa=(\d))?\)")


def parse_log(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    prof = {}   # tag -> {pass: [ms x3]}
    vram = {}   # tag -> dict
    cur_tag = None
    in_gpu_table = False
    for line in text.splitlines():
        m = MARKER.search(line)
        if m:
            cur_tag = m.group(1)
            prof.setdefault(cur_tag, {})
            in_gpu_table = False
            continue
        m = VRAM_MARKER.search(line)
        if m:
            cur_tag = m.group(1)
            continue
        if cur_tag is None:
            continue
        m = VRAM_LINE.search(line)
        if m and cur_tag not in vram:
            vram[cur_tag] = dict(mb=float(m.group(1)), view=m.group(2), probe=m.group(3),
                                 halfres=int(m.group(4)), l1sh=int(m.group(5)), octa=int(m.group(6) or 0))
            cur_tag = None
            continue
        if "GPU Profile for Frame" in line:
            in_gpu_table = True
            continue
        if in_gpu_table and "LogRHI" in line:
            m = ROW.search(line)
            if m:
                name = m.group(13).strip(NAME_TRIM)
                excl = float(m.group(6))
                incl = float(m.group(12))
                bucket = prof[cur_tag].setdefault(name, {"excl": [], "incl": []})
                if len(bucket["excl"]) < 3:
                    bucket["excl"].append(excl)
                    bucket["incl"].append(incl)
            elif line.strip().endswith("ms") is False and "LogBrickGIBench" in line:
                in_gpu_table = False
        elif in_gpu_table and "LogBrickGIBench" in line:
            in_gpu_table = False
    return prof, vram


def med(vals):
    return statistics.median(vals)


def fmt(vals):
    return "`%.3f` [%s]" % (med(vals), ", ".join("%.3f" % v for v in vals))


def load(platform, name):
    p = SHOTS / platform / (name + ".png")
    return np.asarray(Image.open(p).convert("RGB"), dtype=np.float64)


def diff_stats(a, b):
    d = np.abs(a - b)
    lum = d.mean(axis=2)
    return dict(mae=d.mean(), rmse=float(np.sqrt((d ** 2).mean())),
                p99=float(np.percentile(lum, 99)), pmax=float(lum.max()))


def pct(x):
    return "%.3f%%" % (x / 255.0 * 100.0)


def sphere_mask(img):
    """Near-neutral, bright pixels inside the sphere ROI (walls are strongly tinted)."""
    roi = img[SPHERE_ROI]
    spread = roi.max(axis=2) - roi.min(axis=2)
    return (spread < 45.0) & (roi.mean(axis=2) > 150.0)


def curved_metrics(imgs):
    """Red/green directional separation across the central sphere (Indirect view).

    Returns one dict per image. The mask is the intersection over all compared
    modes, so the same sphere pixels are measured regardless of how bright or
    tinted each mode renders. `sep` = left-third mean(R-G) - right-third mean(R-G);
    `rough` = mean |second difference| of the column profile (banding indicator).
    """
    mask = np.logical_and.reduce([sphere_mask(im) for im in imgs])
    counts = mask.sum(axis=0)
    cols = np.where(counts > 40)[0]
    out = []
    for img in imgs:
        rg = img[SPHERE_ROI][..., 0] - img[SPHERE_ROI][..., 1]
        if cols.size < 8:
            out.append(dict(pixels=int(mask.sum()), sep=float("nan"), left=float("nan"),
                            right=float("nan"), rough=float("nan")))
            continue
        prof_rg = np.array([rg[mask[:, c], c].mean() for c in cols])
        third = prof_rg.size // 3
        left = prof_rg[:third].mean()
        right = prof_rg[-third:].mean()
        second = np.abs(np.diff(prof_rg, n=2)).mean()
        # Mid-band only (rows 1/3..2/3): red on the left third vs green on the right third.
        mid = (slice(img[SPHERE_ROI].shape[0] // 3, img[SPHERE_ROI].shape[0] * 2 // 3), slice(None))
        rg_mid, mask_mid = rg[mid], mask[mid]
        mid_cols = np.where(mask_mid.sum(axis=0) > 20)[0]
        if mid_cols.size >= 8:
            mprof = np.array([rg_mid[mask_mid[:, c], c].mean() for c in mid_cols])
            mt = mprof.size // 3
            midgrad = float(mprof[:mt].mean() - mprof[-mt:].mean())
        else:
            midgrad = float("nan")
        out.append(dict(pixels=int(mask.sum()), sep=float(left - right), left=float(left),
                        right=float(right), rough=float(second), midgrad=midgrad))
    return out


def main():
    for platform, log in LOGS.items():
        if not log.exists():
            print("!! missing log", log)
            continue
        prof, vram = parse_log(log)
        print("\n######## %s ########" % platform)

        print("\n## VRAM (Screen Probe pool)")
        for tag in MODES:
            v = vram.get(tag)
            if v:
                flag = v["l1sh"] if DIRECTIONAL == "L1SH" else v["octa"]
                print("| %s | %.3f MB | HalfRes=%d %s=%d |" % (tag, v["mb"], v["halfres"], DIRECTIONAL, flag))

        for zone in ["Z1", "Z4"]:
            tags = MODES
            print("\n## ProfileGPU %s (median of 3, raw samples)" % zone)
            for name in Z1_PASSES:
                row = ["| `%s` |" % name]
                base = None
                for tag in tags:
                    b = prof.get("%s_%s" % (zone, tag), {}).get(name)
                    if b is None or len(b["excl"]) < 3:
                        row.append(" n/a |")
                        continue
                    m = med(b["excl"])
                    if base is None:
                        base = m
                    delta = "" if base in (None, 0) or m == base else " (**%+.1f%%**)" % ((m - base) / base * 100.0)
                    row.append(" %s%s |" % (fmt(b["excl"]), delta))
                print("".join(row))
            for name in ["MobileBrickGI"]:
                row = ["| `%s` (inclusive) |" % name]
                for tag in tags:
                    b = prof.get("%s_%s" % (zone, tag), {}).get(name)
                    row.append(" %s |" % (fmt(b["incl"])) if b and len(b["incl"]) >= 3 else " n/a |")
                print("".join(row))
            row = ["| Integrate+Denoise |"]
            base = None
            for tag in tags:
                s = 0.0
                ok = True
                for name in ["IntegrateScreenProbes", "TemporalDenoise"]:
                    b = prof.get("%s_%s" % (zone, tag), {}).get(name)
                    if not b or len(b["excl"]) < 3:
                        ok = False
                        break
                    s += med(b["excl"])
                if not ok:
                    row.append(" n/a |")
                    continue
                if base is None:
                    base = s
                row.append(" `%.3f`%s |" % (s, "" if s == base else " (**%+.1f%%**)" % ((s - base) / base * 100.0)))
            print("".join(row))
            row = ["| Full Post Chain (OctaReproj+OctaFilter+Integ+Denoise+Comp) |"]
            base = None
            for tag in tags:
                s = 0.0
                ok = True
                for name in POST_CHAIN_PASSES:
                    b = prof.get("%s_%s" % (zone, tag), {}).get(name)
                    if name in ("OctaReproject", "OctaFilter"):
                        if b and len(b["excl"]) >= 3:
                            s += med(b["excl"])
                    else:
                        if not b or len(b["excl"]) < 3:
                            ok = False
                            break
                        s += med(b["excl"])
                if not ok:
                    row.append(" n/a |")
                    continue
                if base is None:
                    base = s
                row.append(" `%.3f`%s |" % (s, "" if s == base else " (**%+.1f%%**)" % ((s - base) / base * 100.0)))
            print("".join(row))

        print("\n## Image parity (DebugView 0 final, 0-255 scale)")
        pairs = [("HalfRes effect (scalar) Z1", "M0_Base_Z1_Final", "M2_Half_Z1_Final"),
                 ("HalfRes effect (%s) Z1" % DIRECTIONAL, "%s_Z1_Final" % M1, "%s_Z1_Final" % M3),
                 ("HalfRes effect (scalar) Z4", "M0_Base_Z4_Final", "M2_Half_Z4_Final"),
                 ("HalfRes effect (%s) Z4" % DIRECTIONAL, "%s_Z4_Final" % M1, "%s_Z4_Final" % M3),
                 ("%s effect (full-res) Z1" % DIRECTIONAL, "M0_Base_Z1_Final", "%s_Z1_Final" % M1),
                 ("%s effect (full-res) Z4" % DIRECTIONAL, "M0_Base_Z4_Final", "%s_Z4_Final" % M1),
                 ("%s+Half vs Base Z1" % DIRECTIONAL, "M0_Base_Z1_Final", "%s_Z1_Final" % M3),
                 ("%s+Half vs Base Z4" % DIRECTIONAL, "M0_Base_Z4_Final", "%s_Z4_Final" % M3)]
        for label, a, b in pairs:
            if not (SHOTS / platform / (a + ".png")).exists() or not (SHOTS / platform / (b + ".png")).exists():
                continue
            s = diff_stats(load(platform, a), load(platform, b))
            print("| %s | %.3f | %s | %.3f | %.1f | %.0f |" % (label, s["mae"], pct(s["mae"]), s["rmse"], s["p99"], s["pmax"]))

        print("\n## %s brightness offset (Indirect view, mean RGB per flat region)" % DIRECTIONAL)
        for reg, (sy, sx) in FLAT_REGIONS.items():
            row = ["| %s |" % reg]
            for tag in ["M0_Base", M1]:
                im = load(platform, "%s_Z1_Indirect" % tag)[sy, sx].mean(axis=(0, 1))
                row.append(" [%.1f, %.1f, %.1f] |" % (im[0], im[1], im[2]))
            print("".join(row))

        print("\n## Temporal stability FullOpt (DebugView 1, consecutive frames)")
        t = [load(platform, "M3_Stab_T%d" % i) for i in range(8)]
        consec = [diff_stats(t[i - 1], t[i])["mae"] for i in range(1, 8)]
        vs0 = max(diff_stats(t[0], t[i])["mae"] for i in range(1, 8))
        print("consecutive MAE: %s | max vs T0: %.4f" % (", ".join("%.4f" % c for c in consec), vs0))

        print("\n## Zone 2 thin-wall dark room (full-frame mean RGB)")
        z2 = load(platform, "M3_FullOpt_Z2_AntiLeak").mean(axis=(0, 1))
        print("| %s | [%.2f, %.2f, %.2f] |" % (M3, z2[0], z2[1], z2[2]))

        print("\n## Curved normal directional detail (sphere, Indirect view; common mask)")
        curved_tags = ["M0_Base", M1, M3]
        curved_imgs = [load(platform, "%s_Curved_Indirect" % tag) for tag in curved_tags]
        for tag, m in zip(curved_tags, curved_metrics(curved_imgs)):
            print("| %s | %d px | left R-G %+.2f | right R-G %+.2f | sep %.2f | mid-band L-R %.2f | roughness %.3f |" % (
                tag, m["pixels"], m["left"], m["right"], m["sep"], m["midgrad"], m["rough"]))
        for label, a, b in [("%s+Half vs Base" % DIRECTIONAL, "M0_Base_Curved_Final", M3 + "_Curved_Final"),
                            ("%s vs Base" % DIRECTIONAL, "M0_Base_Curved_Final", M1 + "_Curved_Final")]:
            s = diff_stats(load(platform, a), load(platform, b))
            print("| %s | MAE %.3f | %s | RMSE %.3f | P99 %.1f |" % (label, s["mae"], pct(s["mae"]), s["rmse"], s["p99"]))

        relief_check = SHOTS / platform / ("M0_Base_Relief_Final.png")
        if relief_check.exists():
            print("\n## Sub-probe (+/-45 deg, ~6.9px facet) corrugated relief directional contrast")
            for suffix in ["Relief_Final", "Relief_Indirect"]:
                print("### %s" % suffix)
                for tag in curved_tags:
                    p = SHOTS / platform / ("%s_%s.png" % (tag, suffix))
                    if not p.exists():
                        continue
                    roi = load(platform, "%s_%s" % (tag, suffix))[RELIEF_ROI]
                    # Column profile of R-G averaged vertically across the ribs
                    rg_col = (roi[..., 0] - roi[..., 1]).mean(axis=0)
                    # High-pass remove slow horizontal red-to-green room gradient (21px moving average)
                    k = 21
                    pad = np.pad(rg_col, k // 2, mode="edge")
                    smooth = np.convolve(pad, np.ones(k) / k, mode="valid")
                    osc = rg_col - smooth
                    # Peak-to-peak alternating facet contrast (90th - 10th percentile of detrended R-G)
                    p90, p10 = np.percentile(osc, 90), np.percentile(osc, 10)
                    std_osc = float(osc.std())
                    mean_luma = float(roi.mean())
                    print("| %s | mean luma %.1f | detrended R-G std %.2f | P90-P10 facet contrast %.2f |" % (
                        tag, mean_luma, std_osc, p90 - p10))


ASSET_PLATFORM_PREFIX = {"MobileES31": "ES31", "DesktopSM6": "SM6"}


def asset_copies():
    return {
        "MobileES31": [
            "M0_Base_Z1_Final", "M2_Half_Z1_Final", M1 + "_Z1_Final", M3 + "_Z1_Final",
            "M0_Base_Z4_Final", "M2_Half_Z4_Final", M3 + "_Z4_Final",
            "M0_Base_Curved_Final", M1 + "_Curved_Final", M3 + "_Curved_Final",
            "M0_Base_Curved_Indirect", M1 + "_Curved_Indirect", M3 + "_Curved_Indirect",
            "M0_Base_Relief_Final", M1 + "_Relief_Final", M3 + "_Relief_Final",
            "M0_Base_Relief_Indirect", M1 + "_Relief_Indirect", M3 + "_Relief_Indirect",
            "M3_FullOpt_Z2_AntiLeak", "M3_Stab_T0",
        ],
        "DesktopSM6": ["M0_Base_Z1_Final", M3 + "_Z1_Final", M3 + "_Curved_Indirect", "M3_FullOpt_Z2_AntiLeak"],
    }


def asset_heats():
    return [  # (name, a, b): |b - a| mean-RGB x12, clipped
        ("Z1_HalfRes_Scalar_DiffHeat", "M0_Base_Z1_Final", "M2_Half_Z1_Final"),
        ("Z1_FullOpt_vs_Base_DiffHeat", "M0_Base_Z1_Final", M3 + "_Z1_Final"),
        ("Z1_M1_vs_Base_DiffHeat", "M0_Base_Z1_Final", M1 + "_Z1_Final"),
        ("Z4_HalfRes_Scalar_DiffHeat", "M0_Base_Z4_Final", "M2_Half_Z4_Final"),
        ("Z4_FullOpt_vs_Base_DiffHeat", "M0_Base_Z4_Final", M3 + "_Z4_Final"),
    ]


def export_assets(dst):
    dst.mkdir(parents=True, exist_ok=True)
    copies, heats = asset_copies(), asset_heats()
    for platform, names in copies.items():
        prefix = ASSET_PLATFORM_PREFIX[platform]
        for name in names:
            src = SHOTS / platform / (name + ".png")
            if src.exists():
                Image.open(src).save(dst / ("%s_%s.png" % (prefix, name)))
        for name, a, b in heats:
            pa, pb = SHOTS / platform / (a + ".png"), SHOTS / platform / (b + ".png")
            if pa.exists() and pb.exists():
                heat = np.clip(np.abs(load(platform, b) - load(platform, a)).mean(axis=2) * 12.0, 0, 255)
                Image.fromarray(heat.astype(np.uint8)).save(dst / ("%s_%s.png" % (prefix, name)))
    print("assets written to", dst)


def sh_kernel_check():
    """Ground-truth check of the L1 SH irradiance kernels used by the L1SH path.

    Radiance is sampled uniformly on the hemisphere (same as the shader), projected with the
    shader's storage convention, and compared against the cosine-weighted ground truth at the
    probe normal. Linear SH uses the band-limited kernel 0.25 + 0.5*cos(theta); the Geomerics
    reconstruction is the non-linear variant actually evaluated in BrickGIScreenProbe.usf.
    """
    rng = np.random.default_rng(1)
    n = 1_000_000
    u, v = rng.random(n), rng.random(n)
    ct = u
    st = np.sqrt(1.0 - ct * ct)
    ph = 2.0 * np.pi * v
    w = np.stack([st * np.cos(ph), st * np.sin(ph), ct], 1)
    pdf = 1.0 / (2.0 * np.pi)
    axis = np.array([0.0, 0.0, 1.0])

    def geomerics(l0, l1):
        r = min(np.linalg.norm(l1) / (2.0 * l0), 1.0) if l0 > 1e-9 else 0.0
        q = 0.5 * (1.0 + float(l1 @ axis) / max(np.linalg.norm(l1), 1e-9))
        return l0 * ((1.0 - r) + 2.0 * r * (1.0 + r) * max(q, 1e-5) ** (1.0 + 2.0 * r))

    cases = [
        ("uniform hemisphere", lambda x: np.ones(len(x))),
        ("cos lobe (frontal)", lambda x: np.maximum(x[:, 2], 0.0)),
        ("cos^4 lobe (frontal)", lambda x: np.maximum(x[:, 2], 0.0) ** 4),
        ("horizon ring (cos<0.3)", lambda x: np.where(x[:, 2] < 0.3, 1.0, 0.2)),
        ("front patch (cos>0.8)", lambda x: np.where(x[:, 2] > 0.8, 1.0, 0.2)),
        ("tilted lobe (+X)", lambda x: np.maximum(0.5 + 0.5 * x[:, 0], 0.0) * (x[:, 2] > 0)),
    ]
    print("\n## L1 SH kernel ground-truth check (irradiance at probe normal)")
    for name, lof in cases:
        L = lof(w)
        l0 = 0.5 * np.pi * L.mean()
        l1 = np.pi * (L[:, None] * w).mean(0)
        truth = (L * np.maximum(w @ axis, 0.0) / pdf).mean()
        lin = l0 + float(l1 @ axis)
        geo = geomerics(l0, l1)
        print("| %s | r=%.3f | truth %.4f | linear %.3f | Geomerics %.3f | linear/truth %.3f | Geomerics/truth %.3f |" % (
            name, np.linalg.norm(l1) / (2.0 * l0), truth, lin, geo, lin / truth, geo / truth))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    configure("octa" if "--suite" in sys.argv and sys.argv[sys.argv.index("--suite") + 1] == "octa" else "brixel")
    if "--assets" in sys.argv:
        export_assets(ASSET_DIR)
    if "--sh-check" in sys.argv:
        sh_kernel_check()
    if "--sh-check" not in sys.argv and "--assets-only" not in sys.argv:
        main()

"""Crytek Sponza (VCTRenderer classic scene) BrickGI benchmark analyzer.

Usage:
    python Scripts/analyze_sponza.py
"""
import re
from pathlib import Path
import numpy as np
from PIL import Image

import analyze_brixelab as ab

ROOT = Path(__file__).resolve().parents[1]
LOGS = {
    "MobileES31": ROOT / "Saved/Logs/BrickGI_Sponza_ES31.log",
    "DesktopSM6": ROOT / "Saved/Logs/BrickGI_Sponza_SM6.log",
}
SHOTS = ROOT / "Saved/Screenshots/BrickGI_Sponza"
MODES = ["S0_ScalarBase", "S1_ScalarHalf", "S2_OctaStochAdapt", "S3_OctaStochAdaptHalf"]
PASSES = [
    "BrickDirectLighting", "BrickRadiosity",
    "AdaptiveProbeMark", "AdaptiveProbeSpawn", "SetupAdaptiveProbeIndirectArgs",
    "OctaReproject", "TraceScreenProbesHDDA", "OctaFilter",
    "IntegrateScreenProbes", "TemporalDenoise", "BrickGIComposite",
    "MobileBrickGI",
]
FG_PASSES = [
    "GenerateScreenProbes",
    "AdaptiveProbeMark", "AdaptiveProbeSpawn", "SetupAdaptiveProbeIndirectArgs",
    "ReprojectScreenProbes", "OctaReproject",
    "TraceScreenProbesHDDA",
    "OctaFilter", "FilterScreenProbes", "BuildScreenProbeMipmap",
    "IntegrateScreenProbes", "TemporalDenoise", "BrickGIComposite",
]


def parse_sponza_log(log_path):
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    prof = {}
    stats = {}
    brick_info = None
    cur_marker = None
    cur_stats = None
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
        if "Active Bricks:" in line and not brick_info:
            brick_info = line.strip()
        if cur_marker:
            pm = re.search(r"([0-9.]+)%\s+([0-9.]+)ms\s+([A-Za-z0-9_.]+)", line)
            if pm:
                val = float(pm.group(2))
                pname = pm.group(3)
                if pname in PASSES or pname in FG_PASSES:
                    prof[cur_marker].setdefault(pname, []).append(val)
    return prof, stats, brick_info


def mean_luma(platform, name):
    p = SHOTS / platform / (name + ".png")
    if not p.exists():
        return None
    im = np.asarray(Image.open(p).convert("RGB"), dtype=np.float64)
    return im.mean(axis=(0, 1))


def run():
    for platform, log in LOGS.items():
        if not log.exists():
            print("!! missing log", log)
            continue
        prof_ab, _ = ab.parse_log(log)
        prof_c, stats, brick_info = parse_sponza_log(log)
        for mk, pd in prof_c.items():
            prof_ab.setdefault(mk, {})
            for pn, vals in pd.items():
                if pn not in prof_ab[mk]:
                    prof_ab[mk][pn] = {"excl": vals}

        print("\n######## %s (Crytek Sponza 262k tris, 25cm voxels) ########" % platform)
        if brick_info:
            print("Scene Bricks:", brick_info)
        if stats:
            print("\n## VRAM (BrickGI.DumpStats)")
            for tag in MODES:
                if tag in stats:
                    m = re.search(r"Screen Probe History\s*:\s*([0-9.]+)\s*MB\s*\(([^)]+)\)", stats[tag])
                    if m:
                        print("| %s | `%s MB` | %s |" % (tag, m.group(1), m.group(2)))

        for cam in ["Cam1", "Cam4"]:
            print("\n## ProfileGPU %s (median of 3 [raw], ms)" % cam)
            print("| Pass | " + " | ".join(MODES) + " |")
            print("| :--- | " + " | ".join([":---"] * len(MODES)) + " |")
            for name in PASSES:
                row = ["| `%s` |" % name]
                for tag in MODES:
                    b = prof_ab.get("%s_%s" % (cam, tag), {}).get(name)
                    if not b or len(b["excl"]) < 3:
                        row.append(" — |")
                    else:
                        row.append(" %s |" % ab.fmt(b["excl"]))
                print("".join(row))
            row = ["| **Full FinalGather** |"]
            for tag in MODES:
                s = 0.0
                for pn in FG_PASSES:
                    b = prof_ab.get("%s_%s" % (cam, tag), {}).get(pn)
                    if b and len(b["excl"]) >= 3:
                        s += ab.med(b["excl"])
                row.append(" `%.3f` |" % s)
            print("".join(row))

        print("\n## Visual Brightness Lift (DirectOnly -> S2_OctaStochAdapt, mean RGB 0-255)")
        for cam, dname, gname in [
            ("Cam1_Atrium", "Cam1_Atrium_DirectOnly", "Cam1_Atrium_S2_OctaStochAdapt_Final"),
            ("Cam2_Curtains", "Cam2_Curtains_DirectOnly", "Cam2_Curtains_S2_OctaStochAdapt_Final"),
            ("Cam3_Colonnade", "Cam3_Colonnade_DirectOnly", "Cam3_Colonnade_S2_OctaStochAdapt_Final"),
            ("Cam4_Gallery", "Cam4_Gallery_DirectOnly", "Cam4_Gallery_S2_OctaStochAdapt_Final"),
        ]:
            d = mean_luma(platform, dname)
            g = mean_luma(platform, gname)
            if d is not None and g is not None:
                dl, gl = float(d.mean()), float(g.mean())
                print("| %s | Direct `[%.1f, %.1f, %.1f]` (%.1f) -> BrickGI `[%.1f, %.1f, %.1f]` (%.1f) | **%+.1f (%.2fx)** |" % (
                    cam, d[0], d[1], d[2], dl, g[0], g[1], g[2], gl, gl - dl, gl / max(dl, 1e-3)))


if __name__ == "__main__":
    run()

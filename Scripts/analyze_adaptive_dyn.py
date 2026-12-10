#!/Users/ruikou/.venvs/brickgi/bin/python3
"""Convergence curves for -BrickGIAdaptiveDynTest (DebugView=1 indirect-only screenshots).

residual(f) = MAE(shot_f, final) / MAE(pre, final)   (1 = not yet reacting, 0 = fully converged)
Reports the curve per scenario/config and the first frame where residual <= 0.25 / 0.10 (linear interpolation).

Usage: analyze_adaptive_dyn.py DIR_A [DIR_B ...]   (each dir holds Dyn_<Scenario>_{pre,fNNNN,final}.png)
"""
import os
import re
import sys

import numpy as np
from PIL import Image

SCENARIOS = ["LightOff", "LightOn", "SunOff", "SunOn", "WallMove"]


def load(path):
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.float32)


def mae(a, b):
    return float(np.abs(a - b).mean())


def curve(d, sc):
    final = load(os.path.join(d, f"Dyn_{sc}_final.png"))
    pre = load(os.path.join(d, f"Dyn_{sc}_pre.png"))
    span = mae(pre, final)
    pts = [(0, 1.0)]
    for name in sorted(os.listdir(d)):
        m = re.match(rf"Dyn_{sc}_f(\d+)\.png$", name)
        if m:
            pts.append((int(m.group(1)), mae(load(os.path.join(d, name)), final) / max(span, 1e-6)))
    return span, sorted(pts)


def first_below(pts, thr):
    for (f0, r0), (f1, r1) in zip(pts, pts[1:]):
        if r1 <= thr:
            return f1 if r0 <= thr else f0 + (f1 - f0) * (r0 - thr) / max(r0 - r1, 1e-9)
    return float("nan")


def main():
    dirs = sys.argv[1:]
    if not dirs:
        sys.exit(__doc__)
    for sc in SCENARIOS:
        curves = {}
        for d in dirs:
            if os.path.exists(os.path.join(d, f"Dyn_{sc}_final.png")):
                curves[os.path.basename(d.rstrip("/"))] = curve(d, sc)
        if not curves:
            continue
        frames = [f for f, _ in next(iter(curves.values()))[1]]
        print(f"\n### {sc}  (变化幅度 MAE(pre,final)/255: " + ", ".join(f"{k}={v[0]:.2f}" for k, v in curves.items()) + ")")
        print("| 帧 | " + " | ".join(curves) + " |")
        print("| ---: | " + " | ".join("---:" for _ in curves) + " |")
        for i, f in enumerate(frames):
            print(f"| {f} | " + " | ".join(f"{v[1][i][1]:.3f}" if i < len(v[1]) else "—" for v in curves.values()) + " |")
        for thr in (0.25, 0.10):
            print(f"| **残差≤{thr:.2f} 所需帧** | " + " | ".join(f"**{first_below(v[1], thr):.0f}**" for v in curves.values()) + " |")


if __name__ == "__main__":
    main()

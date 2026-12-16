#!/usr/bin/env python3
"""Capture and quantitatively evaluate iOS BrickGI temporal stability, spatial noise, and edge disocclusion.

Usage:
  # 1) Capture screenshots on connected iPhone (without xctrace / -BrickGINoScreenshot) and analyze:
  python3 Scripts/measure_ios_stability.py --configs H I

  # 2) Offline analysis of an existing shots directory (optionally compared against a baseline):
  python3 Scripts/measure_ios_stability.py --analyze Saved/iPhone17ProMax_H_Quality_Latest/shots \
      --baseline Saved/iPhone17ProMax_H_Quality/shots
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from typing import Any

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

try:
    import numpy as np  # type: ignore
    from PIL import Image  # type: ignore

    HAS_NUMPY_PIL = True
except ImportError:
    np = None  # type: ignore
    Image = None  # type: ignore
    HAS_NUMPY_PIL = False

REMOTE_SHOTS_DIR = "Documents/BrickGIProject/Saved/Screenshots/BrickGI_Bench/MobileES31"
REMOTE_CMDLINE = "Documents/uecommandline.txt"
REMOTE_LOG = "Documents/BrickGIProject/Saved/Logs/BrickGIProject.log"

SHOT_FILES = [
    "01_Z1_Cornell_DirectOnly.png",
    "02_Z1_Cornell_BrickGI_RadOff.png",
    "03_Z1_Cornell_BrickGI_RadOn.png",
    "03b_Z1_Cornell_BrickGI_RadOn_T3.png",
    "03c_Z1_Cornell_BrickGI_RadOn_T6.png",
    "03d_Z1_Cornell_RadOn_T55.png",
    "04_Z1_Cornell_IndirectOnly.png",
    "04_Indir_T1.png",
    "04_Indir_T2.png",
    "04_Indir_T3.png",
    "04_Indir_T4.png",
    "04_Indir_T5.png",
    "04_Indir_T6.png",
    "04_Indir_T7.png",
    "07_Z2_ThinWall_DirectOnly.png",
    "08_Z2_ThinWall_BrickGI_AntiLeak.png",
    "09_Z2_ThinWall_IndirectOnly.png",
    "09b_Z2_ThinWall_Voxel6FaceDebug.png",
    "09c_Z2_ThinWall_VoxelNormals.png",
    "10b_Z3_Before_IndirectOnly.png",
    "11b_Z3_After_IndirectOnly.png",
    "12_Z4_Corridor_DirectOnly.png",
    "13_Z4_Corridor_BrickGI.png",
    "14a_CamMotion_Mid.png",
    "14b_CamMotion_End.png",
    "14c_CamMotion_Settled.png",
]


# ---------------------------------------------------------------------------
# PNG decoding (fast PIL+numpy path, plus pure-Python stdlib fallback)
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _load_png_pure(path: pathlib.Path, stride: int = 2) -> tuple[int, int, list[tuple[int, int, int]]]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG file: {path}")
    pos = 8
    w = h = bit_depth = color_type = 0
    idat_parts: list[bytes] = []
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat_parts.append(chunk)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Unsupported PNG format (depth={bit_depth}, type={color_type}): {path}")
    bpp = 3 if color_type == 2 else 4
    raw = zlib.decompress(b"".join(idat_parts))
    row_bytes = w * bpp
    prev = bytearray(row_bytes)
    pixels: list[tuple[int, int, int]] = []
    out_w = (w + stride - 1) // stride
    out_h = (h + stride - 1) // stride

    idx = 0
    for y in range(h):
        ftype = raw[idx]
        idx += 1
        cur = bytearray(raw[idx : idx + row_bytes])
        idx += row_bytes
        if ftype == 1:  # Sub
            for i in range(bpp, row_bytes):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(row_bytes):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(row_bytes):
                a = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(row_bytes):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth(a, b, c)) & 0xFF
        elif ftype != 0:
            raise ValueError(f"Unknown PNG filter {ftype}")
        prev = cur
        if y % stride == 0:
            for x in range(0, w, stride):
                o = x * bpp
                pixels.append((cur[o], cur[o + 1], cur[o + 2]))
    return out_w, out_h, pixels


def load_rgb(path: pathlib.Path, stride: int) -> Any:
    """Return float32 RGB array of shape (H, W, 3) in [0, 255] if numpy available, else dict."""
    if HAS_NUMPY_PIL:
        im = Image.open(path).convert("RGB")
        arr = np.asarray(im, dtype=np.float32)
        if stride > 1:
            arr = arr[::stride, ::stride, :]
        return arr
    w, h, pixels = _load_png_pure(path, stride=stride)
    return {"w": w, "h": h, "pixels": pixels}


def to_luma(img: Any) -> Any:
    if HAS_NUMPY_PIL:
        return 0.2126 * img[:, :, 0] + 0.7152 * img[:, :, 1] + 0.0722 * img[:, :, 2]
    return {
        "w": img["w"],
        "h": img["h"],
        "luma": [0.2126 * r + 0.7152 * g + 0.0722 * b for (r, g, b) in img["pixels"]],
    }


def percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * p
    f = int(math.floor(k))
    c = min(f + 1, len(sorted_vals) - 1)
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def pair_diff_stats(img_a: Any, img_b: Any) -> dict[str, float]:
    if HAS_NUMPY_PIL:
        diff = np.abs(img_a - img_b)
        luma_diff = np.abs(to_luma(img_a) - to_luma(img_b))
        return {
            "mae": float(diff.mean()),
            "rmse": float(np.sqrt(np.mean((img_a - img_b) ** 2))),
            "p99": float(np.percentile(luma_diff, 99.0)),
            "max": float(luma_diff.max()),
            "gt5_pct": float((luma_diff > 5.0).mean() * 100.0),
            "gt10_pct": float((luma_diff > 10.0).mean() * 100.0),
        }
    pa, pb = img_a["pixels"], img_b["pixels"]
    n = len(pa)
    sum_abs = 0.0
    sum_sq = 0.0
    ldiffs: list[float] = []
    gt5 = gt10 = 0
    for (r1, g1, b1), (r2, g2, b2) in zip(pa, pb):
        dr, dg, db = abs(r1 - r2), abs(g1 - g2), abs(b1 - b2)
        sum_abs += dr + dg + db
        sum_sq += dr * dr + dg * dg + db * db
        ld = abs(0.2126 * (r1 - r2) + 0.7152 * (g1 - g2) + 0.0722 * (b1 - b2))
        ldiffs.append(ld)
        if ld > 5.0:
            gt5 += 1
        if ld > 10.0:
            gt10 += 1
    ldiffs.sort()
    return {
        "mae": sum_abs / (3.0 * n),
        "rmse": math.sqrt(sum_sq / (3.0 * n)),
        "p99": percentile(ldiffs, 0.99),
        "max": ldiffs[-1] if ldiffs else 0.0,
        "gt5_pct": gt5 * 100.0 / n,
        "gt10_pct": gt10 * 100.0 / n,
    }


def temporal_std_stats(imgs: list[Any]) -> dict[str, float]:
    if HAS_NUMPY_PIL:
        stack = np.stack([to_luma(im) for im in imgs], axis=0)
        std_map = stack.std(axis=0)
        return {
            "mean_std": float(std_map.mean()),
            "p95_std": float(np.percentile(std_map, 95.0)),
            "p99_std": float(np.percentile(std_map, 99.0)),
            "max_std": float(std_map.max()),
        }
    lumas = [to_luma(im)["luma"] for im in imgs]
    k = len(lumas)
    n = len(lumas[0])
    stds: list[float] = []
    for i in range(n):
        vals = [lumas[t][i] for t in range(k)]
        m = sum(vals) / k
        var = sum((v - m) ** 2 for v in vals) / k
        stds.append(math.sqrt(var))
    stds.sort()
    return {
        "mean_std": sum(stds) / n,
        "p95_std": percentile(stds, 0.95),
        "p99_std": percentile(stds, 0.99),
        "max_std": stds[-1] if stds else 0.0,
    }


def spatial_noise_stats(img: Any, roi: tuple[float, float, float, float] | None = None) -> dict[str, float]:
    """High-frequency spatial noise via 3x3 median filter residual |L - median3x3(L)|."""
    if HAS_NUMPY_PIL:
        luma = to_luma(img)
        h, w = luma.shape
        if roi:
            x0, y0, x1, y1 = int(w * roi[0]), int(h * roi[1]), int(w * roi[2]), int(h * roi[3])
            luma = luma[y0:y1, x0:x1]
        # 3x3 neighborhood stack
        pad = np.pad(luma, 1, mode="edge")
        nbrs = np.stack(
            [
                pad[dy : dy + luma.shape[0], dx : dx + luma.shape[1]]
                for dy in range(3)
                for dx in range(3)
            ],
            axis=0,
        )
        med = np.median(nbrs, axis=0)
        res = np.abs(luma - med)
        return {
            "luma_mean": float(luma.mean()),
            "hf_mae": float(res.mean()),
            "hf_p99": float(np.percentile(res, 99.0)),
            "firefly_gt6_pct": float((res > 6.0).mean() * 100.0),
            "firefly_gt12_pct": float((res > 12.0).mean() * 100.0),
        }
    lm = to_luma(img)
    w, h, data = lm["w"], lm["h"], lm["luma"]
    x0 = int(w * roi[0]) if roi else 1
    y0 = int(h * roi[1]) if roi else 1
    x1 = int(w * roi[2]) if roi else w - 1
    y1 = int(h * roi[3]) if roi else h - 1
    x0, y0 = max(1, x0), max(1, y0)
    x1, y1 = min(w - 1, x1), min(h - 1, y1)
    res_list: list[float] = []
    luma_sum = 0.0
    gt6 = gt12 = 0
    for y in range(y0, y1):
        row_u = (y - 1) * w
        row_c = y * w
        row_d = (y + 1) * w
        for x in range(x0, x1):
            c = data[row_c + x]
            luma_sum += c
            win = [
                data[row_u + x - 1], data[row_u + x], data[row_u + x + 1],
                data[row_c + x - 1], c, data[row_c + x + 1],
                data[row_d + x - 1], data[row_d + x], data[row_d + x + 1],
            ]
            win.sort()
            r = abs(c - win[4])
            res_list.append(r)
            if r > 6.0:
                gt6 += 1
            if r > 12.0:
                gt12 += 1
    n = max(1, len(res_list))
    res_list.sort()
    return {
        "luma_mean": luma_sum / n,
        "hf_mae": sum(res_list) / n,
        "hf_p99": percentile(res_list, 0.99),
        "firefly_gt6_pct": gt6 * 100.0 / n,
        "firefly_gt12_pct": gt12 * 100.0 / n,
    }


def roi_mean_rgb(img: Any, roi: tuple[float, float, float, float]) -> tuple[float, float, float]:
    if HAS_NUMPY_PIL:
        h, w, _ = img.shape
        x0, y0, x1, y1 = int(w * roi[0]), int(h * roi[1]), int(w * roi[2]), int(h * roi[3])
        patch = img[y0:y1, x0:x1, :]
        return (float(patch[:, :, 0].mean()), float(patch[:, :, 1].mean()), float(patch[:, :, 2].mean()))
    w, h, px = img["w"], img["h"], img["pixels"]
    x0, y0, x1, y1 = int(w * roi[0]), int(h * roi[1]), int(w * roi[2]), int(h * roi[3])
    sr = sg = sb = 0.0
    cnt = 0
    for y in range(y0, y1):
        base = y * w
        for x in range(x0, x1):
            r, g, b = px[base + x]
            sr += r
            sg += g
            sb += b
            cnt += 1
    cnt = max(1, cnt)
    return (sr / cnt, sg / cnt, sb / cnt)


def border_stats(img: Any, settled: Any | None = None, frac: float = 0.05) -> dict[str, float]:
    """Measure dark dropout pixels (< 5/255 luma) along the outer 5% screen border."""
    if HAS_NUMPY_PIL:
        luma = to_luma(img)
        h, w = luma.shape
        bx, by = max(1, int(w * frac)), max(1, int(h * frac))
        mask = np.zeros((h, w), dtype=bool)
        mask[:by, :] = True
        mask[-by:, :] = True
        mask[:, :bx] = True
        mask[:, -bx:] = True
        bl = luma[mask]
        out = {
            "border_luma": float(bl.mean()),
            "border_dark_pct": float((bl < 5.0).mean() * 100.0),
        }
        if settled is not None:
            sl = to_luma(settled)[mask]
            out["border_mae_vs_settled"] = float(np.abs(bl - sl).mean())
        return out
    lm = to_luma(img)
    w, h, data = lm["w"], lm["h"], lm["luma"]
    bx, by = max(1, int(w * frac)), max(1, int(h * frac))
    sdata = to_luma(settled)["luma"] if settled is not None else None
    lsum = dark = cnt = 0
    dsum = 0.0
    for y in range(h):
        in_y = y < by or y >= h - by
        base = y * w
        for x in range(w):
            if in_y or x < bx or x >= w - bx:
                v = data[base + x]
                lsum += v
                if v < 5.0:
                    dark += 1
                if sdata is not None:
                    dsum += abs(v - sdata[base + x])
                cnt += 1
    cnt = max(1, cnt)
    out = {
        "border_luma": lsum / cnt,
        "border_dark_pct": dark * 100.0 / cnt,
    }
    if sdata is not None:
        out["border_mae_vs_settled"] = dsum / cnt
    return out


# ---------------------------------------------------------------------------
# Full suite analysis
# ---------------------------------------------------------------------------

def analyze_shots(shots_dir: pathlib.Path, stride: int) -> dict[str, Any]:
    def load_opt(name: str) -> Any | None:
        p = shots_dir / name
        return load_rgb(p, stride) if p.is_file() else None

    res: dict[str, Any] = {
        "shots_dir": str(shots_dir),
        "backend": "numpy+PIL" if HAS_NUMPY_PIL else f"pure-python (stride={stride})",
    }

    # 1. IndirectOnly temporal stability (T0..T7)
    indir_names = ["04_Z1_Cornell_IndirectOnly.png"] + [f"04_Indir_T{i}.png" for i in range(1, 8)]
    indir_imgs = [im for im in (load_opt(n) for n in indir_names) if im is not None]
    if len(indir_imgs) >= 2:
        pairs = [pair_diff_stats(indir_imgs[i], indir_imgs[i + 1]) for i in range(len(indir_imgs) - 1)]
        tstd = temporal_std_stats(indir_imgs)
        res["indir_temporal"] = {
            "frames": len(indir_imgs),
            "pair_mae_mean": sum(p["mae"] for p in pairs) / len(pairs),
            "pair_mae_max": max(p["mae"] for p in pairs),
            "pair_rmse_mean": sum(p["rmse"] for p in pairs) / len(pairs),
            "pair_p99_mean": sum(p["p99"] for p in pairs) / len(pairs),
            "pair_max_spike": max(p["max"] for p in pairs),
            "flicker_gt5_pct": sum(p["gt5_pct"] for p in pairs) / len(pairs),
            "flicker_gt10_pct": sum(p["gt10_pct"] for p in pairs) / len(pairs),
            **tstd,
        }

    # 2. Final Lit RadOn temporal stability & long-horizon drift
    r0 = load_opt("03_Z1_Cornell_BrickGI_RadOn.png")
    r3 = load_opt("03b_Z1_Cornell_BrickGI_RadOn_T3.png")
    r6 = load_opt("03c_Z1_Cornell_BrickGI_RadOn_T6.png")
    r55 = load_opt("03d_Z1_Cornell_RadOn_T55.png")
    if r0 is not None and r3 is not None and r6 is not None:
        d03 = pair_diff_stats(r0, r3)
        d36 = pair_diff_stats(r3, r6)
        rad_stab: dict[str, Any] = {
            "short_mae_mean": 0.5 * (d03["mae"] + d36["mae"]),
            "short_p99_mean": 0.5 * (d03["p99"] + d36["p99"]),
        }
        if r55 is not None:
            d055 = pair_diff_stats(r0, r55)
            l0 = roi_mean_rgb(r0, (0.30, 0.20, 0.70, 0.70))
            l55 = roi_mean_rgb(r55, (0.30, 0.20, 0.70, 0.70))
            rad_stab["long_t55_mae"] = d055["mae"]
            rad_stab["long_t55_p99"] = d055["p99"]
            rad_stab["long_luma_drift"] = (
                (0.2126 * l55[0] + 0.7152 * l55[1] + 0.0722 * l55[2])
                - (0.2126 * l0[0] + 0.7152 * l0[1] + 0.0722 * l0[2])
            )
        res["radon_temporal"] = rad_stab

    # 3. Spatial noise & fireflies on IndirectOnly (Z1 full + Z1 flat backwall + Z2 dark room)
    if indir_imgs:
        res["spatial_z1_indir_full"] = spatial_noise_stats(indir_imgs[0])
        res["spatial_z1_backwall"] = spatial_noise_stats(indir_imgs[0], roi=(0.35, 0.25, 0.65, 0.55))
    z2_indir = load_opt("09_Z2_ThinWall_IndirectOnly.png")
    if z2_indir is not None:
        res["spatial_z2_dark_indir"] = spatial_noise_stats(z2_indir)

    # 4. Camera motion edge-disocclusion check
    cm_mid = load_opt("14a_CamMotion_Mid.png")
    cm_end = load_opt("14b_CamMotion_End.png")
    cm_set = load_opt("14c_CamMotion_Settled.png")
    if cm_mid is not None and cm_end is not None and cm_set is not None:
        end_vs_set = pair_diff_stats(cm_end, cm_set)
        res["cam_motion"] = {
            "mid_border": border_stats(cm_mid),
            "end_border": border_stats(cm_end, settled=cm_set),
            "settled_border": border_stats(cm_set),
            "end_vs_settled_mae": end_vs_set["mae"],
            "end_vs_settled_p99": end_vs_set["p99"],
        }

    # 5. Core GI correctness guards
    guards: dict[str, Any] = {}
    d_img = load_opt("01_Z1_Cornell_DirectOnly.png")
    ro_img = load_opt("02_Z1_Cornell_BrickGI_RadOff.png")
    if d_img is not None and ro_img is not None and r0 is not None:
        def luma_roi(im: Any) -> float:
            r, g, b = roi_mean_rgb(im, (0.35, 0.25, 0.65, 0.55))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        guards["z1_backwall_luma"] = {
            "direct": luma_roi(d_img),
            "rad_off": luma_roi(ro_img),
            "rad_on": luma_roi(r0),
        }
    if indir_imgs:
        lr, lg, _ = roi_mean_rgb(indir_imgs[0], (0.20, 0.25, 0.40, 0.60))
        rr, rg, _ = roi_mean_rgb(indir_imgs[0], (0.60, 0.25, 0.80, 0.60))
        guards["z1_color_bleed"] = {"left_r_minus_g": lr - lg, "right_g_minus_r": rg - rr}
    z2_final = load_opt("08_Z2_ThinWall_BrickGI_AntiLeak.png")
    if z2_final is not None:
        guards["z2_antileak_final_rgb"] = roi_mean_rgb(z2_final, (0.25, 0.25, 0.75, 0.75))
    if z2_indir is not None:
        guards["z2_antileak_indir_rgb"] = roi_mean_rgb(z2_indir, (0.25, 0.25, 0.75, 0.75))
    z3_b = load_opt("10b_Z3_Before_IndirectOnly.png")
    z3_a = load_opt("11b_Z3_After_IndirectOnly.png")
    if z3_b is not None and z3_a is not None:
        guards["z3_dynamic_indir_mae"] = pair_diff_stats(z3_b, z3_a)["mae"]
    z4_d = load_opt("12_Z4_Corridor_DirectOnly.png")
    z4_g = load_opt("13_Z4_Corridor_BrickGI.png")
    if z4_d is not None and z4_g is not None:
        def luma_full(im: Any) -> float:
            r, g, b = roi_mean_rgb(im, (0.10, 0.10, 0.90, 0.90))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b
        guards["z4_corridor_luma"] = {"direct": luma_full(z4_d), "brickgi": luma_full(z4_g)}
    res["guards"] = guards
    return res


def format_report(label: str, cur: dict[str, Any], base: dict[str, Any] | None = None) -> str:
    lines: list[str] = [
        f"# iOS GI 稳定性与噪点定量评估（{label}）",
        "",
        f"- 评估时间：`{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`",
        f"- 截图目录：`{cur['shots_dir']}`（计算后端：`{cur['backend']}`）",
    ]
    if base:
        lines.append(f"- 对比基线：`{base['shots_dir']}`")
    lines.append("")

    def delta_str(v: float, bv: float | None, lower_better: bool = True, unit: str = "") -> str:
        if bv is None:
            return "—"
        d = v - bv
        pct = (d / bv * 100.0) if abs(bv) > 1e-6 else 0.0
        good = (d <= 0) if lower_better else (d >= 0)
        tag = "改善" if (abs(pct) >= 3.0 and good) else ("持平" if abs(pct) < 3.0 else "上升")
        return f"{d:+.3f}{unit} ({pct:+.1f}%, {tag})"

    # Table 1: Temporal Stability
    it = cur.get("indir_temporal")
    bit = base.get("indir_temporal") if base else None
    rt = cur.get("radon_temporal")
    brt = base.get("radon_temporal") if base else None
    lines.append("## 1. 时间稳定性（闪烁与长时收敛）")
    lines.append("")
    if base:
        lines.append("| 指标 | 基线 | **当前** | 变化 | 阈值参考 |")
        lines.append("| :--- | ---: | ---: | :---: | :--- |")
    else:
        lines.append("| 指标 | **当前** | 阈值参考 |")
        lines.append("| :--- | ---: | :--- |")

    def add_row(name: str, val: float, bval: float | None, ref: str, fmt: str = ".3f", unit: str = "", lower_better: bool = True) -> None:
        v_s = f"**{val:{fmt}}{unit}**"
        if base:
            b_s = f"{bval:{fmt}}{unit}" if bval is not None else "—"
            lines.append(f"| {name} | {b_s} | {v_s} | {delta_str(val, bval, lower_better, unit)} | {ref} |")
        else:
            lines.append(f"| {name} | {v_s} | {ref} |")

    if it:
        add_row("IndirectOnly 帧间 MAE (/255)", it["pair_mae_mean"], bit["pair_mae_mean"] if bit else None, "< 0.60 优秀")
        add_row("IndirectOnly 帧间最大 MAE (/255)", it["pair_mae_max"], bit["pair_mae_max"] if bit else None, "< 0.80 优秀")
        add_row("IndirectOnly 帧间 P99 差值 (/255)", it["pair_p99_mean"], bit["pair_p99_mean"] if bit else None, "< 3.0 无局部闪烁")
        add_row("IndirectOnly 帧间最大单像素尖峰 (/255)", it["pair_max_spike"], bit["pair_max_spike"] if bit else None, "< 25 无强萤火虫")
        add_row("IndirectOnly 闪烁像素占比 (|Δ|>5/255)", it["flicker_gt5_pct"], bit["flicker_gt5_pct"] if bit else None, "< 0.50%", ".3f", "%")
        add_row("IndirectOnly 8帧每像素时间 σ 均值 (/255)", it["mean_std"], bit["mean_std"] if bit else None, "< 0.50 稳定")
        add_row("IndirectOnly 8帧每像素时间 σ P99 (/255)", it["p99_std"], bit["p99_std"] if bit else None, "< 2.50 无局部抖动")
    if rt:
        add_row("Final RadOn 短期帧间 MAE (T0→T3→T6)", rt["short_mae_mean"], brt["short_mae_mean"] if brt else None, "< 0.40 稳定")
        if "long_t55_mae" in rt:
            add_row("Final RadOn 长时漂移 MAE (T0→T55)", rt["long_t55_mae"], brt.get("long_t55_mae") if brt else None, "< 1.00 无发散")
            add_row("Final RadOn 长时亮度漂移 (T55-T0)", abs(rt["long_luma_drift"]), abs(brt["long_luma_drift"]) if (brt and "long_luma_drift" in brt) else None, "< 1.00 单调收敛")
    lines.append("")

    # Table 2: Spatial Noise & Fireflies
    sz1 = cur.get("spatial_z1_indir_full")
    bsz1 = base.get("spatial_z1_indir_full") if base else None
    sbw = cur.get("spatial_z1_backwall")
    bsbw = base.get("spatial_z1_backwall") if base else None
    sz2 = cur.get("spatial_z2_dark_indir")
    bsz2 = base.get("spatial_z2_dark_indir") if base else None
    lines.append("## 2. 空间噪点与萤火虫（3×3 中值残差）")
    lines.append("")
    if base:
        lines.append("| 指标 | 基线 | **当前** | 变化 | 阈值参考 |")
        lines.append("| :--- | ---: | ---: | :---: | :--- |")
    else:
        lines.append("| 指标 | **当前** | 阈值参考 |")
        lines.append("| :--- | ---: | :--- |")
    if sz1:
        add_row("Z1 IndirectOnly 全屏高频噪点 MAE (/255)", sz1["hf_mae"], bsz1["hf_mae"] if bsz1 else None, "< 1.00 干净")
        add_row("Z1 IndirectOnly 全屏高频 P99 (/255)", sz1["hf_p99"], bsz1["hf_p99"] if bsz1 else None, "< 5.00 无斑点")
        add_row("Z1 IndirectOnly 萤火虫像素 (>6/255)", sz1["firefly_gt6_pct"], bsz1["firefly_gt6_pct"] if bsz1 else None, "< 0.50%", ".3f", "%")
    if sbw:
        add_row("Z1 平坦背墙 ROI 高频噪点 MAE (/255)", sbw["hf_mae"], bsbw["hf_mae"] if bsbw else None, "< 0.50 细腻")
        add_row("Z1 平坦背墙 ROI 萤火虫 (>6/255)", sbw["firefly_gt6_pct"], bsbw["firefly_gt6_pct"] if bsbw else None, "< 0.10%", ".3f", "%")
    if sz2:
        add_row("Z2 暗室 IndirectOnly 高频噪点 MAE (/255)", sz2["hf_mae"], bsz2["hf_mae"] if bsz2 else None, "< 0.80 暗部干净")
        add_row("Z2 暗室 IndirectOnly 萤火虫 (>6/255)", sz2["firefly_gt6_pct"], bsz2["firefly_gt6_pct"] if bsz2 else None, "< 0.20%", ".3f", "%")
    lines.append("")

    # Table 3: Camera Motion Edge-Disocclusion
    cm = cur.get("cam_motion")
    bcm = base.get("cam_motion") if base else None
    if cm:
        lines.append("## 3. 镜头旋转边缘解遮挡稳定性（`14a/14b/14c`）")
        lines.append("")
        if base:
            lines.append("| 指标 | 基线 | **当前** | 变化 | 阈值参考 |")
            lines.append("| :--- | ---: | ---: | :---: | :--- |")
        else:
            lines.append("| 指标 | **当前** | 阈值参考 |")
            lines.append("| :--- | ---: | :--- |")
        add_row("运动中(Mid) 屏幕边缘 5% 死黑像素 (<5/255)", cm["mid_border"]["border_dark_pct"], bcm["mid_border"]["border_dark_pct"] if bcm else None, "越低越好", ".3f", "%")
        add_row("停稳瞬间(End) 屏幕边缘 5% 死黑像素 (<5/255)", cm["end_border"]["border_dark_pct"], bcm["end_border"]["border_dark_pct"] if bcm else None, "接近 Settled", ".3f", "%")
        add_row("完全稳态(Settled) 屏幕边缘 5% 死黑像素", cm["settled_border"]["border_dark_pct"], bcm["settled_border"]["border_dark_pct"] if bcm else None, "参考基线", ".3f", "%")
        add_row("End vs Settled 边缘 5% MAE (/255)", cm["end_border"]["border_mae_vs_settled"], bcm["end_border"]["border_mae_vs_settled"] if bcm else None, "< 3.0 快速补齐")
        add_row("End vs Settled 全屏 MAE (/255)", cm["end_vs_settled_mae"], bcm["end_vs_settled_mae"] if bcm else None, "< 2.5 无明显拖影")
        lines.append("")

    # Section 4: Correctness Guards
    g = cur.get("guards", {})
    if g:
        lines.append("## 4. GI 正确性防回归校核")
        lines.append("")
        if "z1_backwall_luma" in g:
            zl = g["z1_backwall_luma"]
            lines.append(f"- **Zone 1 背墙亮度 (Direct → RadOff → RadOn)**：`{zl['direct']:.2f} → {zl['rad_off']:.2f} → {zl['rad_on']:.2f}`")
        if "z1_color_bleed" in g:
            cb = g["z1_color_bleed"]
            lines.append(f"- **Zone 1 色溢**：Left(R-G)=`{cb['left_r_minus_g']:+.2f}`，Right(G-R)=`{cb['right_g_minus_r']:+.2f}`")
        if "z2_antileak_final_rgb" in g:
            fr = g["z2_antileak_final_rgb"]
            lines.append(f"- **Zone 2 0.5m 薄墙防漏光 Final RGB**：`[{fr[0]:.2f}, {fr[1]:.2f}, {fr[2]:.2f}]`")
        if "z3_dynamic_indir_mae" in g:
            lines.append(f"- **Zone 3 动态物体移动 IndirectOnly 响应 MAE**：`{g['z3_dynamic_indir_mae']:.2f}/255`（确认收紧混合未扼杀动态响应）")
        if "z4_corridor_luma" in g:
            cl = g["z4_corridor_luma"]
            lines.append(f"- **Zone 4 走廊亮度 (Direct → BrickGI)**：`{cl['direct']:.2f} → {cl['brickgi']:.2f}`")
        lines.append("")

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Device capture (xcrun devicectl, no xctrace / no -BrickGINoScreenshot)
# ---------------------------------------------------------------------------

def capture_on_ios(cfg: str, device_arg: str) -> pathlib.Path:
    import rerun_sec41_ios as ios  # type: ignore

    if cfg not in ios.CONFIG_CVARS:
        sys.exit(f"Unknown config '{cfg}'. Available: {', '.join(ios.CONFIG_CVARS)}")

    env = ios.build_env(lock_medium=False)
    devicectl_id, _, device_label = ios.detect_ios_device(env, device_arg)
    out_root = PROJECT_DIR / "Saved" / f"iPhone17ProMax_{cfg}_Quality_Latest"
    shots_dir = out_root / "shots"
    if shots_dir.exists():
        shutil.rmtree(shots_dir)
    shots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(prefix="uecommandline_", suffix=".txt", mode="w", encoding="utf-8", delete=False) as tf:
        cmdline_path = pathlib.Path(tf.name)
        tf.write(f"-BrickGIBench -dpcvars={ios.CONFIG_CVARS[cfg]}")

    try:
        print(f"[Quality Capture] Device: {device_label} | Config: {cfg}")
        print(f"  Uploading uecommandline.txt (screenshots ENABLED)...")
        ios.copy_to_device(env, devicectl_id, cmdline_path, REMOTE_CMDLINE)

        launch_log = out_root / "launch.log"
        print(f"  Launching {ios.BUNDLE_ID} via devicectl...")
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

        log_dst = out_root / "BrickGIProject.log"
        ios.copy_from_device(env, devicectl_id, REMOTE_LOG, log_dst)
        if "BRICKGI_BENCHMARK_COMPLETE" not in log_dst.read_text(errors="ignore"):
            print("  WARNING: BrickGIProject.log missing BRICKGI_BENCHMARK_COMPLETE!", file=sys.stderr)

        print(f"  Pulling screenshots from {REMOTE_SHOTS_DIR} -> {shots_dir} ...")
        # Copy whole MobileES31 directory if supported, else pull file-by-file
        res = subprocess.run(
            [
                "xcrun", "devicectl", "device", "copy", "from",
                "--device", devicectl_id,
                "--domain-type", "appDataContainer",
                "--domain-identifier", ios.BUNDLE_ID,
                "--source", REMOTE_SHOTS_DIR,
                "--destination", str(shots_dir),
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        # devicectl may nest MobileES31/ inside shots_dir; flatten if needed
        nested = shots_dir / "MobileES31"
        if nested.is_dir():
            for p in nested.glob("*.png"):
                shutil.move(str(p), str(shots_dir / p.name))
            shutil.rmtree(nested, ignore_errors=True)
        if res.returncode != 0 or not list(shots_dir.glob("*.png")):
            for fname in SHOT_FILES:
                subprocess.run(
                    [
                        "xcrun", "devicectl", "device", "copy", "from",
                        "--device", devicectl_id,
                        "--domain-type", "appDataContainer",
                        "--domain-identifier", ios.BUNDLE_ID,
                        "--source", f"{REMOTE_SHOTS_DIR}/{fname}",
                        "--destination", str(shots_dir / fname),
                    ],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        pngs = sorted(shots_dir.glob("*.png"))
        print(f"  Pulled {len(pngs)} PNG screenshots into {shots_dir}")
        if not pngs:
            sys.exit(f"Error: No screenshots pulled from {REMOTE_SHOTS_DIR}. Check {log_dst}")
    finally:
        cmdline_path.unlink(missing_ok=True)
    return out_root


def main() -> None:
    ap = argparse.ArgumentParser(description="Capture & quantify iOS BrickGI stability, noise, and edge disocclusion.")
    ap.add_argument("--configs", nargs="+", default=["H"], help="Configs to capture on iOS (e.g. H I)")
    ap.add_argument("--device", default="", help="Optional iOS device UDID")
    ap.add_argument("--analyze", type=pathlib.Path, default=None, help="Offline analysis of an existing shots directory")
    ap.add_argument("--baseline", type=pathlib.Path, default=None, help="Optional baseline shots directory for comparison")
    ap.add_argument("--stride", type=int, default=0, help="Pixel stride (default: 1 with numpy, 2 in pure-Python fallback)")
    ap.add_argument("--out", type=pathlib.Path, default=None, help="Optional output markdown path")
    args = ap.parse_args()

    stride = args.stride if args.stride > 0 else (1 if HAS_NUMPY_PIL else 2)
    base_metrics = analyze_shots(args.baseline, stride) if args.baseline else None

    if args.analyze:
        cur_metrics = analyze_shots(args.analyze, stride)
        report = format_report(args.analyze.parent.name, cur_metrics, base_metrics)
        print(report)
        if args.out:
            args.out.write_text(report, encoding="utf-8")
            print(f"Report written to {args.out}")
        return

    default_base = PROJECT_DIR / "Saved" / "iPhone17ProMax_H_Quality" / "shots"
    for cfg in args.configs:
        out_root = capture_on_ios(cfg, args.device)
        cur_metrics = analyze_shots(out_root / "shots", stride)
        use_base = base_metrics
        if use_base is None and cfg == "H" and default_base.is_dir():
            use_base = analyze_shots(default_base, stride)
        report = format_report(f"Config {cfg}", cur_metrics, use_base)
        report_path = out_root / "stability_report.md"
        report_path.write_text(report, encoding="utf-8")
        print()
        print(report)
        print(f"Saved report to: {report_path}")


if __name__ == "__main__":
    main()

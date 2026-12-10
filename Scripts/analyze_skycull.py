#!/Users/ruikou/.venvs/brickgi/bin/python3
"""Composite sky-cull A/B analysis (stdlib only).

Inputs
  --intervals  xctrace export of the `metal-gpu-intervals` table (Metal System Trace)
  --log        UE log containing `=== SKYCULL_POSE ...` / `=== SKYCULL_SEGMENT ...` lines (-BrickGISkyCullTest)
  --shots      optional screenshot dir (SkyCull_<Pose>_<Cfg>.png) for image-consistency MAE
  --gpu-gap    optional; min seconds without `BrickGI.*` encoders that marks a segment boundary (default 0.25)

Segmentation: the harness drops r.BrickGI.Enable to 0 for 0.4 s between segments, so `BrickGI.*` encoders vanish.
Each cluster of BrickGI activity = Settle (1.5 s) + Measure (3.0 s); the measure window is taken relative to the
cluster start so a trailing cluster merged with the screenshot tail is still cut correctly.

Metrics per GPU frame (gpu-frame-number):
  LAF   = sum of `LightingAndFog` Fragment intervals (C1/C2 include the merged BrickGIComposite draw)
  Union = union of all BrickGIProject GPU intervals (Vertex/Fragment/Compute)
Merged composite cost = LAF(C1|C2) - LAF(C0) for the same pose (C0 = standalone composite, LAF has no GI draw).
"""
import argparse
import json
import os
import re
import statistics
import struct
import sys
import xml.etree.ElementTree as ET
import zlib

WANTED_TAGS = {"start-time", "duration", "gpu-channel-name", "gpu-frame-number", "formatted-label", "process"}
ENCODER_RE = re.compile(r"(?:Render|Compute|Blit)Encoder: (.*?)\s{2}\(")


def parse_intervals(path, process_prefix="BrickGIProject"):
    values = {}
    rows = []
    for _event, elem in ET.iterparse(path, events=("end",)):
        tag = elem.tag
        if tag in WANTED_TAGS and "id" in elem.attrib:
            values[elem.attrib["id"]] = (elem.attrib.get("fmt", ""), elem.text or "")
        if tag != "row":
            continue
        cols = []
        for child in elem:
            ref = child.attrib.get("ref")
            if ref is not None:
                cols.append(values.get(ref, ("", "")))
            else:
                cols.append((child.attrib.get("fmt", ""), child.text or ""))
        elem.clear()
        if len(cols) < 11:
            continue
        proc_fmt = cols[10][0]
        if not proc_fmt.startswith(process_prefix):
            continue
        try:
            start = int(cols[0][1])
            dur = int(cols[1][1])
            frame = int(cols[3][1]) if cols[3][1] else -1
        except ValueError:
            continue
        label = cols[6][0]
        m = ENCODER_RE.search(label)
        encoder = m.group(1).strip() if m else label.strip()
        rows.append((start, dur, cols[2][0], frame, encoder))
    rows.sort()
    return rows


def parse_log(path):
    poses, segments = {}, []
    pose_re = re.compile(r"SKYCULL_POSE (\S+) target=([\d.]+) measured=([\d.]+).*rot=\(P=([-\d.]+),Y=([-\d.]+)\)")
    seg_re = re.compile(r"SKYCULL_SEGMENT seg=(\d+) pose=(\S+) sky=([-\d.]+) cfg=(\S+) rep=(\d+) t=([\d.]+)")
    with open(path, "r", errors="replace") as f:
        for line in f:
            m = pose_re.search(line)
            if m:
                poses[m.group(1)] = {"target": float(m.group(2)), "measured": float(m.group(3)),
                                     "pitch": float(m.group(4)), "yaw": float(m.group(5))}
                continue
            m = seg_re.search(line)
            if m:
                segments.append({"seg": int(m.group(1)), "pose": m.group(2), "sky": float(m.group(3)),
                                 "cfg": m.group(4), "rep": int(m.group(5)), "wall": float(m.group(6))})
    return poses, segments


def find_clusters(rows, gap_ns):
    marks = [r[0] for r in rows if r[4].startswith("BrickGI.")]
    clusters = []
    for t in marks:
        if clusters and t - clusters[-1][1] <= gap_ns:
            clusters[-1][1] = t
        else:
            clusters.append([t, t])
    return clusters


def union_ns(intervals):
    total, cur_s, cur_e = 0, None, None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total


def frame_metrics(rows, t0, t1):
    frames = {}
    for start, dur, channel, frame, encoder in rows:
        if start < t0 or start >= t1 or frame < 0:
            continue
        fr = frames.setdefault(frame, {"laf": 0, "iv": [], "first": start})
        fr["iv"].append((start, start + dur))
        fr["first"] = min(fr["first"], start)
        if encoder == "LightingAndFog" and channel == "Fragment":
            fr["laf"] += dur
    out = []
    for frame, fr in sorted(frames.items()):
        if fr["first"] < t0 + 1 or not fr["iv"]:
            continue
        out.append({"frame": frame, "laf_ms": fr["laf"] / 1e6, "union_ms": union_ns(fr["iv"]) / 1e6})
    # Drop partial frames at both window edges.
    return out[1:-1] if len(out) > 4 else out


def summarize(values):
    if not values:
        return {"n": 0, "mean": float("nan"), "p50": float("nan"), "p90": float("nan")}
    s = sorted(values)
    return {"n": len(s), "mean": statistics.fmean(s), "p50": statistics.median(s), "p90": s[min(len(s) - 1, int(0.9 * len(s)))]}


# ---------------------------------------------------------------- images (numpy + Pillow, pure-stdlib fallback)
def read_png(path):
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return _read_png_stdlib(path)
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB"), dtype=np.int16)


def _read_png_stdlib(path):
    """Fallback decoder (8-bit RGB/RGBA, non-interlaced) when numpy/Pillow are unavailable."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG: " + path)
    pos, idat, width, height, ctype = 8, bytearray(), 0, 0, 0
    while pos < len(data):
        length, ctag = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctag == b"IHDR":
            width, height, depth, ctype, _c, _f, interlace = struct.unpack(">IIBBBBB", chunk)
            if depth != 8 or interlace != 0 or ctype not in (2, 6):
                raise ValueError("unsupported PNG format: " + path)
        elif ctag == b"IDAT":
            idat += chunk
        elif ctag == b"IEND":
            break
    bpp = 4 if ctype == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(bytes(idat))
    prev = bytearray(stride)
    pixels = bytearray()
    for y in range(height):
        base = y * (stride + 1)
        ftype = raw[base]
        line = bytearray(raw[base + 1:base + 1 + stride])
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        prev = line
        if bpp == 4:
            rgb = bytearray(line)
            del rgb[3::4]
            pixels += rgb
        else:
            pixels += line
    return width, height, pixels


def image_mae(a, b):
    shape_a = getattr(a, "shape", None) or (a[0], a[1])
    shape_b = getattr(b, "shape", None) or (b[0], b[1])
    if tuple(shape_a) != tuple(shape_b):
        return float("nan"), float("nan")
    if hasattr(a, "shape"):  # numpy (H, W, 3) int16
        d = abs(a.astype("int32") - b.astype("int32"))
        return float(d.mean()), int(d.max())
    wa, ha, pa = a  # stdlib (W, H, bytes)
    pb = b[2]
    total = sum(abs(x - y) for x, y in zip(pa, pb))
    maxd = max(abs(x - y) for x, y in zip(pa, pb))
    return total / len(pa), maxd


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--intervals", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--shots", default="")
    ap.add_argument("--gpu-gap", type=float, default=0.25)
    ap.add_argument("--settle", type=float, default=1.5)
    ap.add_argument("--measure", type=float, default=3.0)
    ap.add_argument("--json-out", default="")
    ap.add_argument("--process", default="BrickGIProject", help="trace process name filter (iOS: BrickGIProject, macOS editor: UnrealEditor)")
    args = ap.parse_args()

    poses, segments = parse_log(args.log)
    if not segments:
        sys.exit("no SKYCULL_SEGMENT lines in log")
    rows = parse_intervals(args.intervals, process_prefix=args.process)
    clusters = find_clusters(rows, int(args.gpu_gap * 1e9))
    long_clusters = [c for c in clusters if (c[1] - c[0]) >= 3.5e9]
    print(f"rows={len(rows)} clusters={len(clusters)} (>=3.5s: {len(long_clusters)}) segments_in_log={len(segments)}")
    for i, c in enumerate(clusters):
        print(f"  cluster {i:02d}: start={c[0] / 1e9:8.3f}s dur={(c[1] - c[0]) / 1e9:6.3f}s")
    # Trace time is relative to the recording start; cluster onsets are therefore the authoritative segment starts
    # (each cluster == one Settle+Measure pair, so cluster_start is the settle start). Segment 0 can be fused with the
    # app-startup cluster, in which case it is recovered one segment period before the second cluster.
    cluster_starts = [c[0] / 1e9 for c in long_clusters]
    fuse0 = len(long_clusters) == len(segments) - 1
    if fuse0:
        # Segment 0 predates the first clean cluster: its settle began during app startup, so use the startup cluster
        # onset itself and rely on the per-frame warm-up trim inside frame_metrics.
        period = statistics.median([b - a for a, b in zip(cluster_starts, cluster_starts[1:])])
        cluster_starts = [clusters[0][0] / 1e9] + cluster_starts
        print(f"segment 00 fused with startup cluster (period {period:.3f}s); window anchored at trace start-cluster {cluster_starts[0]:.3f}s")
    if len(cluster_starts) != len(segments):
        sys.exit(f"segment/cluster count mismatch: {len(cluster_starts)} vs {len(segments)}")
    drift = max(b - a for a, b in zip(
        [s["wall"] - segments[0]["wall"] for s in segments],
        [c - cluster_starts[0] for c in cluster_starts]))
    print(f"max log-vs-trace segment drift = {drift * 1000:.1f} ms")

    per_seg = []
    for idx, (seg, start) in enumerate(zip(segments, cluster_starts)):
        if fuse0 and idx == 0:
            # Startup cluster covers only the tail of settle 0 (0.72 s); take the whole span minus a small lead-in.
            t0 = int((start + 0.15) * 1e9)
            t1 = long_clusters[0][1]
        else:
            t0 = int((start + 0.2) * 1e9)
            t1 = int((start + args.measure - 0.1) * 1e9)
        fm = frame_metrics(rows, t0, t1)
        per_seg.append({**seg, "frames": fm})

    # Pool both reps per (pose, cfg).
    table = {}
    for s in per_seg:
        key = (s["pose"], s["cfg"])
        d = table.setdefault(key, {"laf": [], "union": [], "sky": s["sky"]})
        d["laf"] += [f["laf_ms"] for f in s["frames"]]
        d["union"] += [f["union_ms"] for f in s["frames"]]

    pose_order = sorted({s["pose"] for s in per_seg})
    cfgs = ["C0_Tile0", "C1_Tile1Cull0", "C2_Tile1Cull1"]
    result = {"poses": poses, "rows": []}
    print()
    print("| Pose | Sky (CPU ray) | Cfg | N | LAF Frag mean (P50) ms | GPU Union mean (P50) ms |")
    print("| :--- | ---: | :--- | ---: | ---: | ---: |")
    for pose in pose_order:
        for cfg in cfgs:
            d = table.get((pose, cfg))
            if not d:
                continue
            laf, uni = summarize(d["laf"]), summarize(d["union"])
            result["rows"].append({"pose": pose, "sky": d["sky"], "cfg": cfg, "laf": laf, "union": uni})
            print(f"| {pose} | {d['sky'] * 100:.1f}% | {cfg} | {laf['n']} | {laf['mean']:.3f} ({laf['p50']:.3f}) | "
                  f"{uni['mean']:.3f} ({uni['p50']:.3f}) |")

    # C1 vs C2 differ only in whether sky fragments are Early-Z rejected: identical pose/content, so this is the clean
    # attribution of the cull. C0 is reported for context only (its LAF des not contain the merged GI draw, and its
    # LAF level also tracks sky ratio because mobile deferred shading cost depends on visible content).
    print()
    print("| Pose | Sky | LAF C1 (merged, no cull) | LAF C2 (merged + SkyCull) | Saved ms | Saved % | Ideal % (=Sky) | C1 LAF P50 | C2 LAF P50 | C0 LAF (context) |")
    print("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for pose in pose_order:
        r0 = next((r for r in result["rows"] if r["pose"] == pose and r["cfg"] == "C0_Tile0"), None)
        r1 = next((r for r in result["rows"] if r["pose"] == pose and r["cfg"] == "C1_Tile1Cull0"), None)
        r2 = next((r for r in result["rows"] if r["pose"] == pose and r["cfg"] == "C2_Tile1Cull1"), None)
        if not r1 or not r2:
            continue
        saved = r1["laf"]["mean"] - r2["laf"]["mean"]
        pct = saved / r1["laf"]["mean"] * 100 if r1["laf"]["mean"] > 1e-6 else float("nan")
        c0 = f"{r0['laf']['mean']:.3f}" if r0 else "—"
        print(f"| {pose} | {r1['sky'] * 100:.1f}% | {r1['laf']['mean']:.3f} | {r2['laf']['mean']:.3f} | {saved:.3f} | "
              f"{pct:.1f}% | {r1['sky'] * 100:.1f}% | {r1['laf']['p50']:.3f} | {r2['laf']['p50']:.3f} | {c0} |")

    if args.shots:
        print()
        print("| Pose | C1 vs C0 MAE/255 (max) | C2 vs C1 MAE/255 (max) | C2 vs C0 MAE/255 (max) |")
        print("| :--- | ---: | ---: | ---: |")
        result["images"] = []
        for pose in pose_order:
            paths = {c: os.path.join(args.shots, f"SkyCull_{pose}_{c}.png") for c in cfgs}
            if not all(os.path.exists(p) for p in paths.values()):
                continue
            imgs = {c: read_png(p) for c, p in paths.items()}
            m10 = image_mae(imgs["C1_Tile1Cull0"], imgs["C0_Tile0"])
            m21 = image_mae(imgs["C2_Tile1Cull1"], imgs["C1_Tile1Cull0"])
            m20 = image_mae(imgs["C2_Tile1Cull1"], imgs["C0_Tile0"])
            result["images"].append({"pose": pose, "c1_c0": m10, "c2_c1": m21, "c2_c0": m20})
            print(f"| {pose} | {m10[0]:.3f} ({m10[1]}) | {m21[0]:.3f} ({m21[1]}) | {m20[0]:.3f} ({m20[1]}) |")

    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(result, f, indent=1, default=str)


if __name__ == "__main__":
    main()

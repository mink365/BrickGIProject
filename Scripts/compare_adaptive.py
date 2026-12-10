#!/Users/ruikou/.venvs/brickgi/bin/python3
"""A/B of r.BrickGI.AdaptiveLightingInterval on two -BrickGISkyCullTest runs (iPhone Metal System Trace).

Usage:
  compare_adaptive.py --a-intervals A.xml --a-log A.log --b-intervals B.xml --b-log B.log \
                      [--a-shots DIR --b-shots DIR] [--process BrickGIProject]

Segmentation: BrickGI.* encoders vanish during the 0.4 s r.BrickGI.Enable=0 gaps, so each Settle+Measure pair is one
activity cluster. Clusters are matched to log segments from the END (the last cluster also absorbs the screenshot tail,
but its onset is still the last segment's settle start); segments recorded before xctrace attached are dropped.
"""
import argparse
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_skycull as sc  # noqa: E402

LI = "BrickGI.LightingInjection"
FG = "BrickGI.FinalGather"


def segment_windows(rows, segments, settle_skip=0.2, measure=3.0):
    clusters = [c for c in sc.find_clusters(rows, int(0.25e9)) if (c[1] - c[0]) >= 3.5e9]
    n = min(len(clusters), len(segments))
    pairs = list(zip(segments[-n:], clusters[-n:]))
    return [(seg, c[0] + int(settle_skip * 1e9), c[0] + int((measure - 0.1) * 1e9)) for seg, c in pairs]


def window_metrics(rows, t0, t1):
    per = defaultdict(list)
    enc = defaultdict(lambda: defaultdict(int))
    li_dispatch = []
    for start, dur, _ch, frame, name in rows:
        if t0 <= start < t1 and frame >= 0:
            per[frame].append((start, start + dur))
            enc[frame][name] += dur
            if name == LI:
                li_dispatch.append(dur / 1e6)
    frames = sorted(per)[1:-1]  # drop partial edge frames
    busy = [sc.union_ns(per[f]) / 1e6 for f in frames]
    li = [enc[f].get(LI, 0) / 1e6 for f in frames]
    fg = [enc[f].get(FG, 0) / 1e6 for f in frames]
    return {"busy": busy, "li": li, "fg": fg, "li_frames": sum(1 for x in li if x > 0), "li_dispatch": li_dispatch}


def collect(intervals, log, process):
    rows = sc.parse_intervals(intervals, process_prefix=process)
    _poses, segments = sc.parse_log(log)
    wins = segment_windows(rows, segments)
    pooled = defaultdict(lambda: {"busy": [], "li": [], "fg": [], "li_frames": 0, "li_dispatch": [], "sky": 0.0})
    for seg, t0, t1 in wins:
        m = window_metrics(rows, t0, t1)
        d = pooled[(seg["pose"], seg["cfg"])]
        d["sky"] = seg["sky"]
        for k in ("busy", "li", "fg", "li_dispatch"):
            d[k] += m[k]
        d["li_frames"] += m["li_frames"]
    return pooled, len(wins), len(segments)


def p(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))] if s else float("nan")


def mean(v):
    return statistics.fmean(v) if v else float("nan")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a-intervals", required=True)
    ap.add_argument("--a-log", required=True)
    ap.add_argument("--b-intervals", required=True)
    ap.add_argument("--b-log", required=True)
    ap.add_argument("--a-shots", default="")
    ap.add_argument("--b-shots", default="")
    ap.add_argument("--process", default="BrickGIProject")
    args = ap.parse_args()

    A, na, sa = collect(args.a_intervals, args.a_log, args.process)
    B, nb, sb = collect(args.b_intervals, args.b_log, args.process)
    print(f"A: {na}/{sa} segments captured   B: {nb}/{sb} segments captured")

    print()
    print("| Pose | Cfg | N (A/B) | LI ms/帧 A→B | LI 出现率 A→B | LI 单次 P50 A→B | FG ms/帧 A→B | GPU busy mean A→B | busy P90 A→B |")
    print("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    tot = {"a_busy": [], "b_busy": [], "a_li": [], "b_li": []}
    for key in sorted(set(A) & set(B)):
        a, b = A[key], B[key]
        if not a["busy"] or not b["busy"]:
            continue
        tot["a_busy"] += a["busy"]; tot["b_busy"] += b["busy"]
        tot["a_li"] += a["li"]; tot["b_li"] += b["li"]
        print(f"| {key[0]} | {key[1]} | {len(a['busy'])}/{len(b['busy'])} "
              f"| {mean(a['li']):.3f}→{mean(b['li']):.3f} "
              f"| {a['li_frames'] / len(a['li']):.1%}→{b['li_frames'] / len(b['li']):.1%} "
              f"| {statistics.median(a['li_dispatch']) if a['li_dispatch'] else float('nan'):.3f}→"
              f"{statistics.median(b['li_dispatch']) if b['li_dispatch'] else float('nan'):.3f} "
              f"| {mean(a['fg']):.3f}→{mean(b['fg']):.3f} "
              f"| {mean(a['busy']):.3f}→{mean(b['busy']):.3f} | {p(a['busy'], 0.9):.3f}→{p(b['busy'], 0.9):.3f} |")
    print()
    print(f"ALL: LI {mean(tot['a_li']):.3f}→{mean(tot['b_li']):.3f} ms/帧 | "
          f"GPU busy mean {mean(tot['a_busy']):.3f}→{mean(tot['b_busy']):.3f} "
          f"(P50 {statistics.median(tot['a_busy']):.3f}→{statistics.median(tot['b_busy']):.3f}, "
          f"P90 {p(tot['a_busy'], 0.9):.3f}→{p(tot['b_busy'], 0.9):.3f}) "
          f"N={len(tot['a_busy'])}/{len(tot['b_busy'])}")

    if args.a_shots and args.b_shots:
        print()
        print("| Screenshot | MAE/255 (A vs B) | max |")
        print("| :--- | ---: | ---: |")
        for name in sorted(os.listdir(args.a_shots)):
            pa, pb = os.path.join(args.a_shots, name), os.path.join(args.b_shots, name)
            if not name.endswith(".png") or not os.path.exists(pb):
                continue
            mae, mx = sc.image_mae(sc.read_png(pa), sc.read_png(pb))
            print(f"| {name[:-4]} | {mae:.3f} | {mx} |")


if __name__ == "__main__":
    main()

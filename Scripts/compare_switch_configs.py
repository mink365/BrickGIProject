#!/Users/ruikou/.venvs/brickgi/bin/python3
"""Compare switch-only configurations recorded with a Metal System Trace (iPhone, no test harness).

Every run is the same binary launched with no -BrickGI* test flag (static PlayerStart camera) and a different
-dpcvars set, so nothing in the harness overrides the switches. Per-frame GPU busy and per-encoder time are
averaged over the steady part of the trace.

Usage:
  compare_switch_configs.py --log-a A.log --log-b B.log ... LABEL=intervals.xml [LABEL=intervals.xml ...]
                             [--skip-s 20] [--perfstate LABEL=perfstate.xml ...]
"""
import argparse
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_skycull as sc  # noqa: E402

CONFIG_CVARS = ["Enable", "Radiosity", "QuarterRate", "HDDAOpt", "L1SH", "HalfRes", "Octa", "Adaptive", "HwVox"]


def steady_metrics(xml, skip_s, process):
    rows = sc.parse_intervals(xml, process_prefix=process)
    t_first = rows[0][0]
    t_min = t_first + int(skip_s * 1e9)
    per = defaultdict(list)
    enc = defaultdict(lambda: defaultdict(int))
    for start, dur, _ch, frame, name in rows:
        if frame >= 0 and start >= t_min:
            per[frame].append((start, start + dur))
            enc[frame][name] += dur
    frames = sorted(per)[1:-1]
    busy = [sc.union_ns(per[f]) / 1e6 for f in frames]
    names = {}
    for f in frames:
        for name, dur in enc[f].items():
            names.setdefault(name, []).append(dur / 1e6)
    return {"frames": len(frames), "busy": busy, "names": names}


def pct(v, q):
    s = sorted(v)
    return s[min(len(s) - 1, int(q * len(s)))]


def logged_config(log):
    text = open(log, errors="replace").read()
    i = text.find("CVars: ")
    return text[i:i + 230].splitlines()[0] if i >= 0 else "(no CVars line in log)"


def perf_states(paths):
    import xml.etree.ElementTree as ET
    out = {}
    for item in paths:
        label, path = item.split("=", 1)
        vals, w, tot = {}, defaultdict(int), 0
        for _, e in ET.iterparse(path, events=("end",)):
            if "id" in e.attrib and e.tag != "row":
                vals[e.attrib["id"]] = e.attrib.get("fmt", "")
            if e.tag == "row":
                try:
                    d = int(list(e)[1].text)
                    w[vals.get(list(e)[2].attrib.get("ref"), "?")] += d
                    tot += d
                except (TypeError, ValueError, IndexError, AttributeError):
                    pass
                e.clear()
        out[label] = ", ".join(f"{k} {v / tot:.1%}" for k, v in sorted(w.items(), key=lambda x: -x[1])) if tot else "n/a"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", help="LABEL=intervals.xml")
    ap.add_argument("--log", action="append", default=[], help="LABEL=run.log (prints the logged CVars line)")
    ap.add_argument("--perfstate", action="append", default=[], help="LABEL=gpu-performance-state-intervals.xml")
    ap.add_argument("--skip-s", type=float, default=20.0)
    ap.add_argument("--process", default="BrickGIProject")
    args = ap.parse_args()

    res = {}
    for item in args.runs:
        label, path = item.split("=", 1)
        res[label] = steady_metrics(path, args.skip_s, args.process)

    labels = list(res)
    print("steady window: trace start + %gs, first/last frame dropped" % args.skip_s)
    for item in args.log:
        label, path = item.split("=", 1)
        print(f"logged CVars [{label}]: {logged_config(path)}")
    ps = perf_states(args.perfstate)
    for label in labels:
        if label in ps:
            print(f"GPU perf state [{label}]: {ps[label]}")

    print()
    print("| 指标 (ms/帧) | " + " | ".join(labels) + " |")
    print("| :--- | " + " | ".join("---:" for _ in labels) + " |")
    print("| 稳态帧数 | " + " | ".join(str(res[l]["frames"]) for l in labels) + " |")
    for title, fn in (("GPU busy mean", statistics.fmean), ("GPU busy P50", statistics.median),
                      ("GPU busy P90", lambda v: pct(v, 0.90))):
        print(f"| {title} | " + " | ".join(f"{fn(res[l]['busy']):.3f}" for l in labels) + " |")
    # BrickGI compute total = mean of the BrickGI.* encoders (each encoder appears once per frame or not at all)
    gi = {}
    for l in labels:
        gi[l] = sum(statistics.fmean(v) for n, v in r["names"].items() if n.startswith("BrickGI."))
    print("| **BrickGI compute 合计** | " + " | ".join(f"**{gi[l]:.3f}**" for l in labels) + " |")

    all_names = sorted({n for l in labels for n in res[l]["names"]},
                       key=lambda n: -max(statistics.fmean(res[l]["names"][n]) for l in labels if n in res[l]["names"]))
    print()
    print("| Encoder | " + " | ".join(labels) + " |")
    print("| :--- | " + " | ".join("---:" for _ in labels) + " |")
    for n in all_names:
        cells = []
        for l in labels:
            v = res[l]["names"].get(n)
            cells.append(f"{statistics.fmean(v):.3f}" if v else "—")
        if any(c != "—" for c in cells):
            print(f"| {n[:60]} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()

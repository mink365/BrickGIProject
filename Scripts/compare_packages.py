#!/Users/ruikou/.venvs/brickgi/bin/python3
"""Compare iOS packages measured with -BrickGISkyCullTest (5 sky-ratio poses x 3 cfg x 2 reps, 30 segments).

Only frames whose GPU time is >= 95% inside the "Minimum" performance state are used, because the heavy
configurations push the device out of the induced state. SSAO is always reported as the untouched reference
pass: its per-frame sum and single-interval mean must match between packages for the comparison to be valid.

Usage:
  compare_packages.py --log LABEL=run.log --perfstate LABEL=perfstate.xml LABEL=intervals.xml [LABEL=intervals.xml ...]
                      [--process BrickGIProject]
"""
import argparse
import bisect
import os
import statistics as st
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze_skycull as sc  # noqa: E402
import compare_adaptive as ca  # noqa: E402

SSAO = "ScreenSpace AO"
REF_PASSES = [SSAO, "TAA", "InitialPass", "L_BrickGI_Test.Sun_DirectionalLight", "LightingAndFog", "PostProcessing"]


def kv(path):
    out = {}
    for _, e in ET.iterparse(path, events=("end",)):
        if "id" in e.attrib and e.tag != "row":
            out[e.attrib["id"]] = e.attrib.get("fmt", "")
        if e.tag == "row":
            yield [(out.get(c.attrib.get("ref"), ""), c.text or "") for c in e]
            e.clear()


def state_segments(path):
    segs = []
    for r in kv(path):
        try:
            segs.append((int(r[0][1]), int(r[0][1]) + int(r[1][1]), r[2][0]))
        except (IndexError, TypeError, ValueError):
            pass
    return sorted(segs)


def analyse(xml, perfstate, log, process):
    rows = sc.parse_intervals(xml, process_prefix=process)
    _poses, segments = sc.parse_log(log)
    segs = state_segments(perfstate)
    starts = [s for s, _, _ in segs]
    iv = defaultdict(list)
    for s, d, _ch, f, _n in rows:
        if f >= 0:
            iv[f].append((s, s + d))
    enc = defaultdict(lambda: defaultdict(int))
    cnt = defaultdict(lambda: defaultdict(int))
    pose = defaultdict(list)
    for seg, t0, t1 in ca.segment_windows(rows, segments):
        frames = sorted({r[3] for r in rows if t0 <= r[0] < t1 and r[3] >= 0})[1:-1]
        for s, d, _ch, f, n in rows:
            if t0 <= s < t1 and f >= 0:
                enc[f][n] += d
                cnt[f][n] += 1
        pose[seg["pose"]] += frames
    pure = []
    for f in sorted(set(sum(pose.values(), []))):
        mn = tot = 0
        for a, b in iv[f]:
            i = max(0, bisect.bisect_right(starts, a) - 1)
            while i < len(segs) and segs[i][0] < b:
                o = max(0, min(b, segs[i][1]) - max(a, segs[i][0]))
                tot += o
                if segs[i][2] == "Minimum":
                    mn += o
                i += 1
        if tot and mn / tot >= 0.95:
            pure.append(f)
    pureset = set(pure)
    busy = {f: sc.union_ns(iv[f]) / 1e6 for f in pure}
    gi = {f: sum(v for n, v in enc[f].items() if n.startswith("BrickGI")) / 1e6 for f in pure}
    allsum = {f: sum(enc[f].values()) / 1e6 for f in pure}
    ssao = {f: enc[f].get(SSAO, 0) / 1e6 for f in pure}
    ssao_cnt = {f: cnt[f].get(SSAO, 0) for f in pure}
    # All segment frames (mixed states included): used for the SSAO-normalized view, where the per-pose median SSAO
    # absorbs both the nominal performance state and the sub-state clock the governor picks for the workload.
    allf = sorted(pureset | set(sum(pose.values(), [])))
    per_pose = {}
    for p, fs in pose.items():
        per_pose[p] = {"n": len(fs), "busy": st.fmean(sc.union_ns(iv[f]) / 1e6 for f in fs),
                       "gi": st.fmean(sum(v for n, v in enc[f].items() if n.startswith("BrickGI")) / 1e6 for f in fs),
                       "ssao": st.median(enc[f].get(SSAO, 0) / 1e6 for f in fs)}
    return {"n_seg": sum(len(v) for v in pose.values()), "n_pure": len(pure), "busy": busy, "gi": gi, "all": allsum,
            "ssao": ssao, "ssao_cnt": ssao_cnt, "enc": enc, "cnt": cnt, "pose": pose, "pureset": pureset,
            "per_pose": per_pose,
            "states": {k: v for k, v in ((k, sum(b - a for a, b, s in segs if s == k)) for k in {s for _, _, s in segs})}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", help="LABEL=metal-gpu-intervals.xml")
    ap.add_argument("--log", action="append", required=True, help="LABEL=run.log")
    ap.add_argument("--perfstate", action="append", required=True, help="LABEL=gpu-performance-state-intervals.xml")
    ap.add_argument("--ref", default="", help="LABEL used as the SSAO normalization reference (default: last run)")
    ap.add_argument("--process", default="BrickGIProject")
    args = ap.parse_args()
    logs = dict(x.split("=", 1) for x in args.log)
    pss = dict(x.split("=", 1) for x in args.perfstate)
    R = {}
    for item in args.runs:
        label, xml = item.split("=", 1)
        R[label] = analyse(xml, pss[label], logs[label], args.process)
    L = list(R)
    ref = args.ref or L[-1]
    poses = ["S00", "S25", "S50", "S75", "S90"]

    def row(title, fn):
        print(f"| {title} | " + " | ".join(fn(R[l]) for l in L) + " |")

    print("| 指标（30 个测量段，仅纯 Minimum 帧） | " + " | ".join(L) + " |")
    print("| :--- | " + " | ".join("---:" for _ in L) + " |")
    row("段内帧数 / 其中纯 Minimum", lambda r: f"{r['n_seg']} / {r['n_pure']} ({r['n_pure'] / r['n_seg']:.1%})")
    row("性能档占比（全 Trace）", lambda r: ", ".join(f"{k} {v / sum(r['states'].values()):.1%}" for k, v in sorted(r["states"].items(), key=lambda x: -x[1])))
    row("**整帧 GPU busy 均值**", lambda r: f"**{st.fmean(r['busy'].values()):.3f}**")
    row("整帧 GPU busy P50", lambda r: f"{st.median(r['busy'].values()):.3f}")
    row("整帧 GPU busy P90", lambda r: f"{sorted(r['busy'].values())[int(len(r['busy']) * 0.9)]:.3f}")
    row("**GI（BrickGI* Encoder）均值**", lambda r: f"**{st.fmean(r['gi'].values()):.3f}**")
    row("全部 Encoder 时长之和", lambda r: f"{st.fmean(r['all'].values()):.3f}")
    row("**SSAO 每帧合计（参考）**", lambda r: f"**{st.fmean(r['ssao'].values()):.3f}**")
    row("SSAO 每帧 P50（参考）", lambda r: f"{st.median(r['ssao'].values()):.3f}")
    row("SSAO 单个区间均值（参考）", lambda r: f"{st.fmean(r['ssao'].values()) / max(st.fmean(r['ssao_cnt'].values()), 1e-9):.3f} × {st.fmean(r['ssao_cnt'].values()):.2f} 个/帧")
    for k in REF_PASSES[1:]:
        row(f"{k[:28]}（参考）", lambda r, k=k: f"{st.fmean([r['enc'][f].get(k, 0) / 1e6 for f in r['busy']]):.3f}")
    print()
    print("| 机位 | " + " | ".join(f"{l} busy / GI / SSAO" for l in L) + " |")
    print("| :--- | " + " | ".join("---:" for _ in L) + " |")
    for p in poses:
        cells = []
        for l in L:
            r = R[l]
            fs = [f for f in r["pose"][p] if f in r["pureset"]]
            cells.append(f"{st.fmean([r['busy'][f] for f in fs]):.3f} / {st.fmean([r['gi'][f] for f in fs]):.3f} / {st.fmean([r['ssao'][f] for f in fs]):.3f} (n={len(fs)})")
        print(f"| {p} | " + " | ".join(cells) + " |")

    # SSAO-normalized view. Even among pure-Minimum frames the untouched passes run ~13-22% faster in the heavy
    # package (the governor picks a higher sub-clock inside the same nominal state), so absolute ms understate it.
    # One pooled factor = reference SSAO / package SSAO (pure-Minimum frames) is applied to busy and GI.
    print()
    print(f"| SSAO 同频归一化（纯 Minimum 帧，基准={ref}） | " + " | ".join(L) + " |")
    print("| :--- | " + " | ".join("---:" for _ in L) + " |")
    fac = {l: st.fmean(R[ref]["ssao"].values()) / st.fmean(R[l]["ssao"].values()) for l in L}
    print("| SSAO 系数（基准 SSAO ÷ 本包 SSAO） | " + " | ".join(f"{fac[l]:.3f}" for l in L) + " |")
    for k in REF_PASSES[1:]:
        print(f"| {k[:28]} 系数（参考） | " + " | ".join(
            f"{st.fmean([R[ref]['enc'][f].get(k, 0) for f in R[ref]['busy']]) / st.fmean([R[l]['enc'][f].get(k, 0) for f in R[l]['busy']]):.3f}" for l in L) + " |")
    nb = {l: st.fmean(R[l]["busy"].values()) * fac[l] for l in L}
    ng = {l: st.fmean(R[l]["gi"].values()) * fac[l] for l in L}
    print("| 整帧 GPU busy（归一化） | " + " | ".join(f"{nb[l]:.3f}" for l in L) + " |")
    print("| GI（归一化） | " + " | ".join(f"{ng[l]:.3f}" for l in L) + " |")
    print("| 相对基准 busy 差值 | " + " | ".join(f"{nb[l] - nb[ref]:+.3f}" for l in L) + " |")
    print("| 相对基准 GI 差值 | " + " | ".join(f"{ng[l] - ng[ref]:+.3f}" for l in L) + " |")
    print("| GI 倍数 | " + " | ".join(f"{ng[l] / ng[ref]:.2f}×" for l in L) + " |")

    names = sorted({n for l in L for f in R[l]["busy"] for n in R[l]["enc"][f] if n.startswith("BrickGI")})
    if names:
        print()
        print("| GI Encoder（ms/帧） | " + " | ".join(L) + " |")
        print("| :--- | " + " | ".join("---:" for _ in L) + " |")
        for n in names:
            print(f"| {n} | " + " | ".join(f"{st.fmean([R[l]['enc'][f].get(n, 0) / 1e6 for f in R[l]['busy']]):.3f}" for l in L) + " |")


if __name__ == "__main__":
    main()

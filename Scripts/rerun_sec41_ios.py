#!/usr/bin/env python3
"""Batch re-run Spec 007 Section 4.1 (A–G), optimized (H, I, H32, I32), and Spec 011 tiers on iOS.

Locks the GPU to the Medium performance state by default via an Xcode Instruments
trace template (~/Workspace/GI/BrickGI_Metal_Med.tracetemplate), automatically
adds -BrickGINoScreenshot (required so FScreenshotRequest does not stall xctrace),
verifies Medium-state coverage per run from gpu-performance-state-intervals,
pulls BrickGIProject.log, and generates a combined ProfileGPU summary report.

Usage:
  Scripts/rerun_sec41_ios.py                                    # Run A–I (N=5 each), Medium-locked
  Scripts/rerun_sec41_ios.py --configs H I H32 I32 -n 3         # Latest optimized (Light12/Rays8 & 32/16)
  Scripts/rerun_sec41_ios.py --configs H_NOST T0 T0_75 T1 T2 T2_75 -n 3  # Spec 011 tiers & ScreenTrace A/B
  Scripts/rerun_sec41_ios.py --no-lock-medium                   # Run without xctrace Medium lock
  Scripts/rerun_sec41_ios.py --device <UDID>                    # Specify iOS device UDID explicitly
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import defaultdict

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
BUNDLE_ID = "com.mink365.BrickGIProject"
REMOTE_CMDLINE = "Documents/uecommandline.txt"
REMOTE_LOG = "Documents/BrickGIProject/Saved/Logs/BrickGIProject.log"
DEFAULT_TEMPLATE = pathlib.Path.home() / "Workspace" / "GI" / "BrickGI_Metal_Med.tracetemplate"

COMMON_CVARS = (
    "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
    "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=0,"
    "r.BrickGI.LightingUpdateInterval=1,r.BrickGI.TileComposite=0,"
    "r.BrickGI.AdaptiveLightingInterval=1"
)

CONFIG_CVARS: dict[str, str] = {
    "A": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=0,r.BrickGI.HalfRes=0,r.BrickGI.L1SH=1,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=32,r.BrickGI.RadiosityRays=16,r.ScreenPercentage=100"
    ),
    "B": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=0,r.BrickGI.L1SH=1,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=32,r.BrickGI.RadiosityRays=16,r.ScreenPercentage=100"
    ),
    "C": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=0,r.BrickGI.HalfRes=0,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=1,r.BrickGI.OctaSHConv=1,r.BrickGI.OctaStochastic=1,"
        "r.BrickGI.LightingBricksPerFrame=32,r.BrickGI.RadiosityRays=16,r.ScreenPercentage=100"
    ),
    "D": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=1,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "E": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "F": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=1,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "G": (
        f"{COMMON_CVARS},r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "H": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "I": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "I_LOWMEM": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75,"
        "r.BrickGI.PoolPreset=1"
    ),
    "H32": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=32,r.BrickGI.RadiosityRays=16,r.ScreenPercentage=100"
    ),
    "I32": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=32,r.BrickGI.RadiosityRays=16,r.ScreenPercentage=75"
    ),
    "H_NOST": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,"
        "r.BrickGI.ScreenTrace=0,r.ScreenPercentage=100"
    ),
    "T0": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.QualityTier=0,r.ScreenPercentage=100"
    ),
    "T0_75": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.QualityTier=0,r.ScreenPercentage=75"
    ),
    "T1": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.QualityTier=1,r.ScreenPercentage=100"
    ),
    "T2": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.QualityTier=2,r.ScreenPercentage=100"
    ),
    "T2_75": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.QualityTier=2,r.ScreenPercentage=75"
    ),
    # Spec 012: Probe-Space Micro-KPCN + Neural Directional Latent + Zero-RT Neural Specular GI
    "H_SPEC": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=0,r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.SpecularGI=1,r.BrickGI.SpecularMaxRoughness=0.65,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "I_SPEC": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=0,r.BrickGI.AdaptiveProbes=0,r.BrickGI.HalfProbeRays=1,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,r.BrickGI.L1SH=0,"
        "r.BrickGI.Octa=0,r.BrickGI.OctaSHConv=0,r.BrickGI.OctaStochastic=0,"
        "r.BrickGI.SpecularGI=1,r.BrickGI.SpecularMaxRoughness=0.65,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16_H": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "N8_H": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=8,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "N16S_H": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.SpecularMaxRoughness=0.65,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "N32_I": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=32,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16_I": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N8_I": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=8,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16S_I": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.SpecularMaxRoughness=0.65,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16_I_NOKPCN": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=0,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16_I_LOWMEM": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75,"
        "r.BrickGI.PoolPreset=1"
    ),
    "N8_I_P6": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=8,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.NeuralGuidedSampling=1,r.BrickGI.ReclaimVisFacePages=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16_I_P6": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.NeuralGuidedSampling=1,r.BrickGI.ReclaimVisFacePages=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N16S_I_P6": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.NeuralGuidedSampling=1,r.BrickGI.ReclaimVisFacePages=1,"
        "r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.SpecularMaxRoughness=0.65,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=75"
    ),
    "N8_H_P6": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=8,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.NeuralGuidedSampling=1,r.BrickGI.ReclaimVisFacePages=1,"
        "r.BrickGI.SpecularGI=0,r.BrickGI.AdaptiveProbes=0,"
        "r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
    "N16S_H_P6": (
        "r.VSync=0,rhi.SyncInterval=0,t.MaxFPS=120,"
        "r.BrickGI.NeuralProbe=1,r.BrickGI.ProbeRayCount=16,r.BrickGI.NeuralKPCN=1,"
        "r.BrickGI.NeuralGuidedSampling=1,r.BrickGI.ReclaimVisFacePages=1,"
        "r.BrickGI.SpecularGI=1,r.BrickGI.NeuralSpecular=1,r.BrickGI.SpecularMaxRoughness=0.65,"
        "r.BrickGI.AdaptiveProbes=0,r.BrickGI.LightingUpdateInterval=2,r.BrickGI.TileComposite=0,"
        "r.BrickGI.AdaptiveLightingInterval=3,r.BrickGI.AdaptiveChangeHoldUpdates=30,"
        "r.BrickGI.HwVoxelize=1,r.BrickGI.HalfRes=1,"
        "r.BrickGI.LightingBricksPerFrame=12,r.BrickGI.RadiosityRays=8,r.ScreenPercentage=100"
    ),
}


def build_env(lock_medium: bool) -> dict[str, str]:
    env = os.environ.copy()
    if subprocess.run(["xcrun", "--find", "devicectl"], env=env, capture_output=True).returncode != 0:
        xcode_dev = pathlib.Path("/Applications/Xcode.app/Contents/Developer")
        if xcode_dev.is_dir():
            env["DEVELOPER_DIR"] = str(xcode_dev)

    if subprocess.run(["xcrun", "--find", "devicectl"], env=env, capture_output=True).returncode != 0:
        sys.exit(
            "Error: 'xcrun devicectl' not found. "
            "Run 'sudo xcode-select -s /Applications/Xcode.app/Contents/Developer' first."
        )
    if lock_medium and subprocess.run(["xcrun", "--find", "xctrace"], env=env, capture_output=True).returncode != 0:
        sys.exit("Error: 'xcrun xctrace' not found. Install or select full Xcode.")
    return env


def list_ios_devices(env: dict[str, str]) -> list[dict[str, object]]:
    with tempfile.NamedTemporaryFile(prefix="brickgi_devices_", suffix=".json", delete=False) as tf:
        json_path = pathlib.Path(tf.name)
    try:
        subprocess.run(
            ["xcrun", "devicectl", "list", "devices", "--json-output", str(json_path)],
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        data = json.loads(json_path.read_text(encoding="utf-8"))
    finally:
        json_path.unlink(missing_ok=True)

    ios_devices: list[dict[str, object]] = []
    for d in data.get("result", {}).get("devices", []):
        hw = d.get("hardwareProperties", {})
        if hw.get("platform") != "iOS":
            continue
        conn = d.get("connectionProperties", {})
        props = d.get("deviceProperties", {})
        caps = {c.get("featureIdentifier") for c in d.get("capabilities", []) if isinstance(c, dict)}
        ident = str(d.get("identifier") or hw.get("udid") or "")
        udid = str(hw.get("udid") or "")
        if not ident:
            continue
        name = props.get("name") or hw.get("marketingName") or hw.get("productType") or "iOS Device"
        model = hw.get("marketingName") or hw.get("productType") or ""
        label = f"{name} ({model})" if model and model not in name else name
        ios_devices.append({
            "identifier": ident,
            "udid": udid,
            "label": label,
            "tunnel": str(conn.get("tunnelState") or ""),
            "transport": str(conn.get("transportType") or ""),
            "has_xfer": "com.apple.coredevice.feature.transferFiles" in caps,
            "is_iphone": hw.get("deviceType") == "iPhone",
        })
    return ios_devices


def detect_ios_device(env: dict[str, str], requested: str = "") -> tuple[str, str, str]:
    """Return (devicectl_identifier, xctrace_udid, label)."""
    ios_devices = list_ios_devices(env)
    if requested:
        # Match exact identifier/UDID or case-insensitive name/model substring; fall back to raw value
        req_low = requested.lower()
        for dev in ios_devices:
            if requested in (dev["identifier"], dev["udid"]) or req_low in str(dev["label"]).lower():
                xc_id = str(dev["udid"] or dev["identifier"])
                return str(dev["identifier"]), xc_id, str(dev["label"])
        return requested, requested, requested

    if not ios_devices:
        sys.exit("Error: No iOS device found via 'xcrun devicectl list devices'. Pass --device <UDID> explicitly.")

    # CoreDevice opens tunnels lazily on first command, so a USB-connected iPhone can report
    # tunnelState="disconnected" and empty capabilities in `list devices` yet work fine once addressed.
    # Rank: already-capable > connected > wired USB > iPhone 17 Pro Max > any iPhone.
    ios_devices.sort(
        key=lambda d: (
            bool(d["has_xfer"]),
            d["tunnel"] == "connected",
            d["transport"] == "wired",
            "17 pro max" in str(d["label"]).lower(),
            bool(d["is_iphone"]),
        ),
        reverse=True,
    )
    if len(ios_devices) > 1:
        print("Detected iOS devices (auto-selecting top match; use --device to override):")
        for d in ios_devices:
            print(
                f"  - {d['label']} | devicectl={d['identifier']} | xctrace={d['udid'] or '?'} "
                f"| transport={d['transport'] or '?'} | tunnel={d['tunnel'] or '?'}"
            )
        print()
    chosen = ios_devices[0]
    xc_id = str(chosen["udid"] or chosen["identifier"])
    return str(chosen["identifier"]), xc_id, str(chosen["label"])


def summarize_perfstate(xml_path: pathlib.Path) -> str:
    ref_map: dict[str, str] = {}
    totals: dict[str, int] = defaultdict(int)
    for _, elem in ET.iterparse(str(xml_path), events=("end",)):
        if "id" in elem.attrib and elem.tag != "row":
            ref_map[elem.attrib["id"]] = elem.attrib.get("fmt", "")
        if elem.tag == "row":
            cols = [(ref_map.get(c.attrib.get("ref", ""), ""), c.text or "") for c in elem]
            try:
                dur = int(cols[1][1])
                state = cols[2][0] or cols[2][1]
                if state:
                    totals[state] += dur
            except (IndexError, ValueError):
                pass
            elem.clear()

    grand = sum(totals.values())
    if grand <= 0:
        return "UNKNOWN (empty perfstate table)"
    parts = [f"{k} {v * 100.0 / grand:.1f}%" for k, v in sorted(totals.items(), key=lambda kv: -kv[1])]
    med_pct = totals.get("Medium", 0) * 100.0 / grand
    warn = " [WARN: Medium < 95%!]" if med_pct < 95.0 else ""
    return ", ".join(parts) + warn


def copy_to_device(env: dict[str, str], udid: str, src: pathlib.Path, dst: str) -> None:
    subprocess.run(
        [
            "xcrun", "devicectl", "device", "copy", "to",
            "--device", udid,
            "--domain-type", "appDataContainer",
            "--domain-identifier", BUNDLE_ID,
            "--source", str(src),
            "--destination", dst,
        ],
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
    )


def copy_from_device(env: dict[str, str], udid: str, src: str, dst: pathlib.Path) -> None:
    subprocess.run(
        [
            "xcrun", "devicectl", "device", "copy", "from",
            "--device", udid,
            "--domain-type", "appDataContainer",
            "--domain-identifier", BUNDLE_ID,
            "--source", src,
            "--destination", str(dst),
        ],
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
    )


def run_single(
    env: dict[str, str],
    devicectl_id: str,
    xctrace_id: str,
    cfg: str,
    run_idx: int,
    total_runs: int,
    out_dir: pathlib.Path,
    lock_medium: bool,
    template: pathlib.Path,
    time_limit: int,
    keep_trace: bool,
) -> None:
    if lock_medium:
        trace_path = out_dir / f"run{run_idx}.trace"
        perf_xml = out_dir / f"perfstate_{run_idx}.xml"
        xctrace_log = out_dir / f"xctrace_{run_idx}.log"

        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            suffix = f" (retry {attempt}/{max_attempts})" if attempt > 1 else ""
            print(f"[Config {cfg}] Run {run_idx}/{total_runs}: launching via xctrace (Medium){suffix}...", flush=True)
            if trace_path.exists():
                shutil.rmtree(trace_path)

            with xctrace_log.open("w", encoding="utf-8") as xlog:
                xres = subprocess.run(
                    [
                        "xcrun", "xctrace", "record",
                        "--template", str(template),
                        "--device", xctrace_id,
                        "--time-limit", f"{time_limit}s",
                        "--output", str(trace_path),
                        "--launch", "--", BUNDLE_ID,
                    ],
                    env=env,
                    stdout=xlog,
                    stderr=subprocess.STDOUT,
                    check=False,
                )

            if trace_path.is_dir():
                break

            err_text = xctrace_log.read_text(errors="ignore").strip()
            if attempt < max_attempts:
                print(f"  xctrace launch failed (rc={xres.returncode}): {err_text.splitlines()[-1] if err_text else 'no trace'}. Retrying in 3s...", flush=True)
                time.sleep(3.0)
            else:
                sys.exit(
                    f"Error: xctrace failed to record after {max_attempts} attempts (rc={xres.returncode}, device={xctrace_id}).\n"
                    f"xctrace log ({xctrace_log}):\n{err_text}"
                )

        exp = subprocess.run(
            [
                "xcrun", "xctrace", "export",
                "--input", str(trace_path),
                "--xpath", '//trace-toc[1]/run[1]/data[1]/table[@schema="gpu-performance-state-intervals"]',
                "--output", str(perf_xml),
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        if exp.returncode == 0 and perf_xml.is_file():
            print(f"  GPU Performance State: {summarize_perfstate(perf_xml)}", flush=True)
        else:
            print(f"  WARNING: failed to export gpu-performance-state-intervals from {trace_path}", file=sys.stderr)
        if not keep_trace:
            shutil.rmtree(trace_path, ignore_errors=True)
        # Brief pause so iOS flushes BrickGIProject.log after app exit
        time.sleep(1.0)
    else:
        print(f"[Config {cfg}] Run {run_idx}/{total_runs}: launching {BUNDLE_ID}...", flush=True)
        launch_log = out_dir / f"launch_{run_idx}.log"
        with launch_log.open("w", encoding="utf-8") as llog:
            subprocess.run(
                [
                    "xcrun", "devicectl", "device", "process", "launch",
                    "--device", devicectl_id,
                    "--terminate-existing",
                    "--console",
                    BUNDLE_ID,
                ],
                env=env,
                stdout=llog,
                stderr=subprocess.STDOUT,
                check=True,
            )

    run_log = out_dir / f"run{run_idx}.log"
    copy_from_device(env, devicectl_id, REMOTE_LOG, run_log)
    text = run_log.read_text(errors="ignore")
    if "BRICKGI_BENCHMARK_COMPLETE" not in text:
        print(f"  WARNING: {run_log.name} did not contain BRICKGI_BENCHMARK_COMPLETE!", file=sys.stderr)
    else:
        print(f"  Saved {run_log} ({run_log.stat().st_size} bytes)", flush=True)


def write_summary(out_suffix: str, lock_medium: bool, template: pathlib.Path) -> pathlib.Path:
    summary_md = PROJECT_DIR / "Saved" / f"sec41_rerun{out_suffix}_summary.md"
    lines: list[str] = [
        f"# Spec 007 Section 4.1 Re-run Summary ({dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        "",
        f"- Lock Medium GPU: `{lock_medium}`",
    ]
    if lock_medium:
        lines.append(f"- Template: `{template}`")
    lines.append("")

    analyzer = SCRIPT_DIR / "analyze_profilegpu_repeats.py"
    for cfg in CONFIG_CVARS:
        rep_dir = PROJECT_DIR / "Saved" / f"iPhone17ProMax_{cfg}_ProfileGPU{out_suffix}" / "repeats"
        logs = sorted(rep_dir.glob("run*.log"))
        if not logs:
            continue
        lines.append(f"## Config {cfg}")
        lines.append("")
        if lock_medium:
            perf_xmls = sorted(rep_dir.glob("perfstate_*.xml"))
            if perf_xmls:
                lines.append("GPU Performance States:")
                for pxml in perf_xmls:
                    lines.append(f"- `{pxml.name}`: {summarize_perfstate(pxml)}")
                lines.append("")
        res = subprocess.run(
            [sys.executable, str(analyzer), "--logs", *[str(p) for p in logs]],
            capture_output=True,
            text=True,
            check=True,
        )
        lines.append(res.stdout.rstrip())
        lines.append("")

    summary_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary_md


def main() -> None:
    ap = argparse.ArgumentParser(description="Batch re-run Spec 007 (A–I, H32, I32) & Spec 011 (H_NOST, T0–T2) on iOS.")
    ap.add_argument(
        "--configs",
        nargs="+",
        default=list("ABCDEFGHI"),
        choices=list(CONFIG_CVARS.keys()),
        help="Configs to run (default: A–I; also supports H32 I32 H_NOST T0 T0_75 T1 T2 T2_75)",
    )
    ap.add_argument("-n", "--runs", type=int, default=5, help="Repeats per config (default: 5)")
    ap.add_argument("--cooldown", type=float, default=3.0, help="Seconds to sleep between runs (default: 3)")
    ap.add_argument("--device", default=os.environ.get("IOS_DEVICE_UDID", ""), help="Target iOS device UDID")
    ap.add_argument(
        "--lock-medium",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Lock GPU to Medium via xctrace template + -BrickGINoScreenshot (default: enabled)",
    )
    ap.add_argument(
        "--template",
        type=pathlib.Path,
        default=DEFAULT_TEMPLATE,
        help=f"Path to Medium .tracetemplate (default: {DEFAULT_TEMPLATE})",
    )
    ap.add_argument("--time-limit", type=int, default=90, help="xctrace --time-limit per run in seconds (default: 90)")
    ap.add_argument("--keep-trace", action="store_true", help="Keep .trace bundles on disk after exporting perfstate")
    args = ap.parse_args()

    template = args.template.expanduser().resolve()
    env = build_env(args.lock_medium)
    if args.lock_medium and not template.exists():
        sys.exit(f"Error: Medium trace template not found at: {template}\nPass --template <path> or --no-lock-medium.")

    devicectl_id, xctrace_id, device_label = detect_ios_device(env, args.device)
    out_suffix = "_Med" if args.lock_medium else ""

    print(f"Target iOS Device : {device_label} (devicectl={devicectl_id}, xctrace={xctrace_id})")
    print(f"Bundle Identifier : {BUNDLE_ID}")
    print(f"Configs to run    : {' '.join(args.configs)} (N={args.runs} each)")
    print(f"Lock Medium GPU   : {args.lock_medium}" + (f" ({template})" if args.lock_medium else ""))
    print()

    with tempfile.NamedTemporaryFile(prefix="uecommandline_", suffix=".txt", mode="w", encoding="utf-8", delete=False) as tf:
        cmdline_path = pathlib.Path(tf.name)

    try:
        for cfg in args.configs:
            out_dir = PROJECT_DIR / "Saved" / f"iPhone17ProMax_{cfg}_ProfileGPU{out_suffix}" / "repeats"
            out_dir.mkdir(parents=True, exist_ok=True)
            for pattern in ("run*.log", "perfstate_*.xml", "xctrace_*.log", "launch_*.log"):
                for stale in out_dir.glob(pattern):
                    stale.unlink(missing_ok=True)

            extra = " -BrickGINoScreenshot" if args.lock_medium else ""
            cmdline_path.write_text(f"-BrickGIBench{extra} -dpcvars={CONFIG_CVARS[cfg]}", encoding="utf-8")

            print("=" * 60)
            print(f"Config {cfg}: uploading uecommandline.txt -> {out_dir}")
            print("=" * 60, flush=True)
            copy_to_device(env, devicectl_id, cmdline_path, REMOTE_CMDLINE)

            for i in range(1, args.runs + 1):
                run_single(
                    env=env,
                    devicectl_id=devicectl_id,
                    xctrace_id=xctrace_id,
                    cfg=cfg,
                    run_idx=i,
                    total_runs=args.runs,
                    out_dir=out_dir,
                    lock_medium=args.lock_medium,
                    template=template,
                    time_limit=args.time_limit,
                    keep_trace=args.keep_trace,
                )
                if i < args.runs and args.cooldown > 0:
                    time.sleep(args.cooldown)
    finally:
        cmdline_path.unlink(missing_ok=True)

    summary_md = write_summary(out_suffix, args.lock_medium, template)
    print(f"\nAll done! Combined summary written to:\n  {summary_md}")


if __name__ == "__main__":
    main()

#!/usr/bin/env bash
set -euo pipefail

UE_ENGINE_DIR="${UE_ENGINE_DIR:-/Volumes/Dev/UnrealEngine}"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
UPROJECT="$PROJECT_DIR/BrickGIProject.uproject"
EDITOR_CMD="$UE_ENGINE_DIR/Engine/Binaries/Mac/UnrealEditor-Cmd"
EDITOR_APP="$UE_ENGINE_DIR/Engine/Binaries/Mac/UnrealEditor.app/Contents/MacOS/UnrealEditor"
BUILD_SH="$UE_ENGINE_DIR/Engine/Build/BatchFiles/Mac/Build.sh"

echo "=== [1/3] Compiling BrickGIProjectEditor (Mac Development) ==="
"$BUILD_SH" BrickGIProjectEditor Mac Development -Project="$UPROJECT" -WaitMutex

echo "=== [2/4] Importing Crytek Sponza glTF & Building Base /Game/Maps/L_Sponza_BrickGI ==="
"$EDITOR_CMD" "$UPROJECT" -unattended -nop4 -nosplash \
  -ExecutePythonScript="$PROJECT_DIR/Scripts/import_sponza_and_build_map.py"

echo "=== [3/4] Importing Showcase 3D Assets & Populating 5 Test Cases ==="
"$EDITOR_CMD" "$UPROJECT" -unattended -nop4 -nosplash \
  -ExecutePythonScript="$PROJECT_DIR/Scripts/setup_sponza_showcase.py"

echo "=== [4/4] Launching Mac Unreal Editor on /Game/Maps/L_Sponza_BrickGI ==="
"$EDITOR_APP" "$UPROJECT" "/Game/Maps/L_Sponza_BrickGI" &
echo "Editor launched! Press Play (PIE) in the viewport to open the MobileBrickGI Debug Panel."

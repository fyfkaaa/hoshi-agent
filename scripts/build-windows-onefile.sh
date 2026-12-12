#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_URL="https://www.python.org/ftp/python/3.13.7/python-3.13.7-embed-amd64.zip"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

command -v cargo-xwin >/dev/null || {
  echo "Install cargo-xwin first: cargo install cargo-xwin" >&2
  exit 1
}
command -v cargo >/dev/null || exit 1
command -v npm >/dev/null || exit 1

curl -fL "$RUNTIME_URL" -o "$WORK/python.zip"
mkdir -p "$WORK/runtime/python" "$WORK/runtime/backend" "$ROOT/build/windows"
unzip -q "$WORK/python.zip" -d "$WORK/runtime/python"
python3 -m pip install \
  --disable-pip-version-check \
  --only-binary=:all: \
  --no-compile \
  --target "$WORK/runtime/python/Lib/site-packages" \
  --platform win_amd64 \
  --python-version 3.13 \
  --implementation cp \
  --abi cp313 \
  -r "$ROOT/backend/requirements-windows.txt"

python3 - "$WORK/runtime/python/python313._pth" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
lines = path.read_text(encoding="utf-8").splitlines()
if "Lib/site-packages" not in lines:
    lines.insert(2, "Lib/site-packages")
lines = ["import site" if line == "#import site" else line for line in lines]
path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

cp "$ROOT/backend/windows_sitecustomize.py" "$WORK/runtime/python/sitecustomize.py"

cp "$ROOT"/backend/*.py "$WORK/runtime/backend/"
python3 - "$WORK/runtime" "$WORK/backend.zip" <<'PY'
import os
import sys
import zipfile

root, output = sys.argv[1:]
with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for current, _, files in os.walk(root):
        for name in files:
            path = os.path.join(current, name)
            archive.write(path, os.path.relpath(path, root))
PY

npm --prefix "$ROOT" run build
HOSHI_BACKEND_BUNDLE="$WORK/backend.zip" cargo-xwin build \
  --manifest-path "$ROOT/src-tauri/Cargo.toml" \
  --release \
  --target x86_64-pc-windows-msvc
install -Dm755 \
  "$ROOT/src-tauri/target/x86_64-pc-windows-msvc/release/Hoshi-VibeCodeTest.exe" \
  "$ROOT/build/windows/Hoshi.exe"

#!/usr/bin/env bash
# Downloads the Kokoro v1.0 voice model (Apache-2.0) from the kokoro-onnx release on GitHub.
set -euo pipefail
dir="${MOSVIDEO_MODELS:-$(dirname "$0")/.cache/models}"
mkdir -p "$dir"
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
for f in kokoro-v1.0.onnx voices-v1.0.bin; do
  [ -s "$dir/$f" ] || curl -fsSL -o "$dir/$f" "$base/$f"
done
echo "models in $dir"

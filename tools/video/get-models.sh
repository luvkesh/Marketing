#!/usr/bin/env bash
# Downloads the Kokoro v1.0 voice model (Apache-2.0) from the kokoro-onnx release on GitHub,
# and Whisper base.en from sherpa-onnx's releases (the take check).
set -euo pipefail
dir="${MOSVIDEO_MODELS:-$(dirname "$0")/.cache/models}"
mkdir -p "$dir"
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
for f in kokoro-v1.0.onnx voices-v1.0.bin; do
  [ -s "$dir/$f" ] || curl -fsSL -o "$dir/$f" "$base/$f"
done
# Whisper base.en (MIT) for listening to every English take (mosvideo/hear.py), int8 files only.
asr="$dir/whisper-base.en"
if [ ! -s "$asr/base.en-encoder.int8.onnx" ]; then
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/w.tar.bz2" https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-base.en.tar.bz2
  tar xjf "$tmp/w.tar.bz2" -C "$tmp"
  mkdir -p "$asr"
  cp "$tmp"/sherpa-onnx-whisper-base.en/base.en-{encoder.int8.onnx,decoder.int8.onnx,tokens.txt} "$asr/"
  rm -rf "$tmp"
fi
# Whisper large-v3 turbo (MIT) for listening to Hindi takes, only where it is asked for: 1 GB.
# Its weights are stored unsigned: on part of GitHub's machines it mishears otherwise (unsigned.py).
if [ "${1:-}" = hindi ] && [ ! -s "$dir/whisper-turbo/turbo-tokens.txt" ]; then
  tmp="$(mktemp -d)"
  curl -fsSL -o "$tmp/w.tar.bz2" https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-turbo.tar.bz2
  tar xjf "$tmp/w.tar.bz2" -C "$tmp"
  mkdir -p "$dir/whisper-turbo"
  for part in encoder decoder; do
    uv run --no-project --with onnx==1.24.0 python "$(dirname "$0")/unsigned.py" \
      "$tmp/sherpa-onnx-whisper-turbo/turbo-$part.int8.onnx" "$dir/whisper-turbo/turbo-$part.uint8.onnx"
  done
  mv "$tmp/sherpa-onnx-whisper-turbo/turbo-tokens.txt" "$dir/whisper-turbo/"  # last: all is there
  rm -rf "$tmp"
fi
echo "models in $dir"

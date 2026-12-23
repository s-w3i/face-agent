#!/usr/bin/env bash
# Run the standalone Qwen server on loopback. No Studio processes are started.
set -eu
cd "$(dirname "$0")"
model="$PWD/models/qwen/Qwen3.5-2B-Q5_K_M.gguf"
if [[ ! -s "$model" ]]; then
  echo "Missing model: $model" >&2
  exit 1
fi
port=${LLM_PORT:-8080}
# This laptop exposes both Intel and NVIDIA Vulkan devices. Use the Quadro.
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json
exec "$PWD/runtime/llama/start" --model "$model" --alias qwen3.5-2b \
  --host 127.0.0.1 --port "$port" --cors-origins "http://127.0.0.1:$port" --offline --no-mmproj \
  --ctx-size 4096 --parallel 1 --threads 4 --batch-size 256 --ubatch-size 128 \
  --gpu-layers auto --cache-ram 128 --reasoning off "$@"

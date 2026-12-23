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
projector="$PWD/models/qwen/mmproj-F16.gguf"
vision=(--no-mmproj)
if [[ -s "$projector" && ${FACE_VISION:-gpu} != off ]]; then
  vision=(--mmproj "$projector" --image-max-tokens 320)
  if [[ ${FACE_VISION:-gpu} == cpu ]]; then
    vision+=(--no-mmproj-offload)
  fi
else
  echo "Image understanding disabled. Check $projector and FACE_VISION." >&2
fi
# This laptop exposes both Intel and NVIDIA Vulkan devices. Use the Quadro.
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json
exec "$PWD/runtime/llama/start" --model "$model" --alias qwen3.5-2b \
  --host 127.0.0.1 --port "$port" --cors-origins "http://127.0.0.1:$port" --offline "${vision[@]}" \
  --ctx-size 4096 --parallel 1 --threads 4 --batch-size 256 --ubatch-size 128 \
  --gpu-layers auto --cache-ram 128 --reasoning off "$@"

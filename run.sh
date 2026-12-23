#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
# Expose the CUDA libraries bundled with this workspace to CTranslate2.
for lib in "$PWD"/.venv/lib/python*/site-packages/nvidia/*/lib; do
    if [[ -d "$lib" ]]; then
        export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
done
exec .venv/bin/python scripts/studio.py "$@"

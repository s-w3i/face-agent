# Face Agent v2

This branch contains the character editor and a local voice conversation harness. Studio controls the character, gaze, animation and device settings. The separate conversation display listens for “Hi” followed by the saved character name.

See [the harness guide](FACE_AGENT_HARNESS.md) for the interaction states, speech recognition, subtitle timing and future RoboCup@Home plans. The current harness supports conversation only.

## Set up on Linux

The development machine uses Python 3.10, NVIDIA CUDA 12.4, Node.js 22.12 or newer, pnpm and PulseAudio-compatible tools (`pactl` and `parec`). The Python dependencies are pinned for that GPU environment.

```sh
python3.10 -m venv .venv
.venv/bin/python -m pip install --extra-index-url https://download.pytorch.org/whl/cu124 -r requirements.txt
pnpm install --frozen-lockfile
pnpm build
```

Download the speech and camera models once, or copy the corresponding directories from an existing installation.

```sh
.venv/bin/python scripts/setup_tracking.py
.venv/bin/hf download Systran/faster-whisper-base.en config.json tokenizer.json vocabulary.txt model.bin --local-dir models/whisper/base.en
.venv/bin/hf download hexgrad/Kokoro-82M config.json kokoro-v1_0.pth voices/af_heart.pt voices/af_nova.pt --local-dir models/kokoro
```

## Start the local services

For conversation, start a compatible llama.cpp server with the Qwen3.5-2B Q5_K_M GGUF model. Model weights and machine-specific runtime binaries are excluded from Git. With `llama-server` on your PATH and the GGUF file in `models/qwen/`, run this in a separate terminal.

```sh
llama-server --model models/qwen/Qwen3.5-2B-Q5_K_M.gguf --alias qwen3.5-2b \
  --host 127.0.0.1 --port 8080 --ctx-size 4096 --parallel 1 --reasoning off
```

The harness reuses this server. Automatic startup via `run-llm.sh` requires the original local Vulkan runtime, including the loader and libraries under `runtime/llama/`.

Run `./run.sh` and wait for the speech models to warm up. Open [Studio](http://127.0.0.1:5173/) to choose devices and save the character, then open [Conversation](http://127.0.0.1:5173/conversation.html) in the same browser profile.

## Tests

```sh
.venv/bin/python -B -m unittest discover -s test
pnpm test
```

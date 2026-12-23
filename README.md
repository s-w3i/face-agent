# Face Agent v2

This branch contains the character editor and a local voice conversation harness. Studio controls the character, gaze, animation and device settings. The separate conversation display listens for “Hi” followed by the saved character name.

See [the harness guide](FACE_AGENT_HARNESS.md) for the interaction states, speech recognition, subtitle timing and future RoboCup@Home plans. The current harness supports conversation only.

## Set up on Linux

The development machine uses Python 3.10, NVIDIA CUDA 12.4, Node.js 22.12 or newer, pnpm and PulseAudio-compatible tools (`pactl`, `parec` and `paplay`). The Python dependencies are pinned for that GPU environment.

```sh
python3.10 -m venv .venv
.venv/bin/python -m pip install --extra-index-url https://download.pytorch.org/whl/cu124 -r requirements.txt
pnpm install --frozen-lockfile
pnpm build
```

Download the speech, camera and Qwen models once, or copy the corresponding directories from an existing installation.

```sh
.venv/bin/python scripts/setup_tracking.py
.venv/bin/hf download unsloth/Qwen3.5-2B-GGUF Qwen3.5-2B-Q5_K_M.gguf mmproj-F16.gguf --revision f6d5376be1edb4d416d56da11e5397a961aca8ae --local-dir models/qwen
.venv/bin/hf download Systran/faster-whisper-base.en config.json tokenizer.json vocabulary.txt model.bin --local-dir models/whisper/base.en
.venv/bin/hf download hexgrad/Kokoro-82M config.json kokoro-v1_0.pth voices/af_heart.pt voices/af_nova.pt --local-dir models/kokoro
```

## Start the local services

For conversation, start a compatible llama.cpp server with the Qwen3.5-2B Q5_K_M GGUF model. Model weights and machine-specific runtime binaries are excluded from Git. With `llama-server` on your PATH and the GGUF file in `models/qwen/`, run this in a separate terminal.

```sh
llama-server --model models/qwen/Qwen3.5-2B-Q5_K_M.gguf --alias qwen3.5-2b \
  --mmproj models/qwen/mmproj-F16.gguf --image-max-tokens 320 \
  --host 127.0.0.1 --port 8080 --ctx-size 4096 --parallel 1 --reasoning off
```

The harness reuses this server. Automatic startup via `run-llm.sh` requires the original local Vulkan runtime, including the loader and libraries under `runtime/llama/`.

Run `./run.sh` and wait for the speech models to warm up. Open [Studio](http://127.0.0.1:5173/) to choose devices and save the character, then open [Conversation](http://127.0.0.1:5173/conversation.html) in the same browser profile.

Conversation listens for the wake phrase automatically and plays replies through the local speaker. Open the top-left menu to see model and device status, select a microphone, speaker or camera, or restart the face agent. Device selections are saved in the browser. A restart ends the current conversation and reconnects the display.

## On-demand images

After waking the character, try “What am I holding?” and then “How about now?” Local Qwen uses the final transcript and recent conversation to choose between answering from text, inspecting one fresh image, or reading a higher-resolution image. The display shows **Looking…** for a visual request. Images stay local. The menu shows Qwen vision readiness. See the [GPU and latency measurements](benchmarks/vision.md) for the tested settings.

## Tests

```sh
.venv/bin/python -B -m unittest discover -s test
pnpm test
```

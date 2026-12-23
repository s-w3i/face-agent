# On-demand image benchmark

Measured locally on 23 December 2026 with a Quadro T1000 Max-Q (4,096 MiB), an i7-10750H and llama.cpp b13642. The language model was Qwen3.5-2B Q5_K_M on Vulkan in every run. The FP16 image projector was either disabled, placed on the GPU or offloaded to the CPU.

The projector and resolution tables cover direct answer generation. They exclude the separate Qwen decision about camera use.

## Camera decision

Run `.venv/bin/python -B scripts/check_camera_decisions.py` with local Qwen running. The script sends 42 text examples and scores whether Qwen asked for a fresh frame. It opens no camera. The examples were used for prompt tuning, so the score describes a regression check. It cannot predict accuracy on new speech or guarantee that a spoken opt-out will be understood.

Two runs matched 40 and 39 of 42 decisions. The run after the service restart had a median decision time of 0.75 seconds for consecutive decisions. It missed requests to count fingers and describe an outfit. It also requested a new frame to repeat a previously read sign.

In a separate six-turn check alternating decisions and answers, the median time for the decision alone was 1.24 seconds. The same “How about now?” stayed in text after arithmetic and requested a fresh frame after a visual question. In-memory red and blue squares replaced the camera feed. Qwen reported both colors and recalled the first color without requesting another image.

## Projector placement

| Projector | Input | Median reply | Slowest warm reply | Idle GPU memory | Peak during warm requests |
|---|---|---:|---:|---:|---:|
| Off | Text | 0.894 s | 0.935 s | 2,545 MiB | 2,582 MiB |
| GPU | Text | 1.116 s | 1.155 s | 3,102 MiB | 3,138 MiB |
| GPU | 640 × 480 | 3.554 s | 3.573 s | 3,102 MiB | 3,148 MiB |
| CPU | Text | 0.898 s | 0.922 s | 2,546 MiB | 2,582 MiB |
| CPU | 640 × 480 | 17.157 s | 17.326 s | 2,546 MiB | 2,586 MiB |

## GPU resolution sweep

| Input | Median reply | Slowest warm reply | Peak GPU memory | Minimum free |
|---|---:|---:|---:|---:|
| Text | 1.095 s | 1.102 s | 3,138 MiB | 765 MiB |
| 384 × 288 | 2.146 s | 2.159 s | 3,155 MiB | 748 MiB |
| 512 × 384 | 2.481 s | 2.516 s | 3,156 MiB | 747 MiB |
| 640 × 480 | 3.489 s | 3.492 s | 3,182 MiB | 721 MiB |

GPU projection was about 4.8 times faster than CPU projection at 640 × 480. Enabling the GPU projector increased idle memory by 557 MiB. The harness uses a 512-pixel long edge for general questions and allows 640 for reading detail. That choice trades latency for detail. The tests did not measure OCR accuracy.

The first image took 20.910 s in the placement run and 12.561 s in the resolution run. The harness now primes vision once with an in-memory blank image on the first conversation connection, without opening the camera. Cold timings vary with shader caches and server state.

## Method and limits

- Each row summarizes five requests after one initial trial. The CSV files include trial 0. Each request launched a concurrent Whisper base.en CUDA INT8_FLOAT16 transcription with Silero VAD and Kokoro speech synthesis. Silero ran on CPU. The normal turn-taking harness usually pauses recognition during generation.
- Latency covers the local HTTP request through the complete structured reply, including image encoding to base64, prompt processing and decoding. It excludes camera acquisition, JPEG compression, microphone endpointing and playback. Text prompts used short arithmetic questions. Image prompts asked for the color of a rectangle, varying color and position. All tested colors were named correctly. This is a latency fixture, not a real-world recognition assessment.
- GPU figures are device-wide readings from nvidia-smi every 100 ms. Idle is sampled after startup before the first measured request. Peak includes the overlapping speech work and can miss brief spikes. Driver reservations explain why used and free may sum to less than 4,096 MiB.
- In a separate integration check, a test utterance on a virtual microphone triggered the awake agent to take one fresh frame from the integrated webcam via the gaze stream. The time from the thinking event to the reply was 3.204 s. No camera image or scene description was saved. This checks the request path, not the factual accuracy of the response.

## Reproduce

Stop the local Studio and LLM first to avoid duplicate GPU allocations. Use an unused port and fresh output filenames. No camera, microphone or speaker is needed for the synthetic benchmark.

```bash
for lib in "$PWD"/.venv/lib/python*/site-packages/nvidia/*/lib; do
  export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
done
export LLM_PORT=8282
.venv/bin/python -B scripts/benchmark_vision.py --output /tmp/vision-placement.csv
.venv/bin/python -B scripts/benchmark_vision.py --modes gpu --edges 384 512 640 --output /tmp/vision-resolution.csv
```

Raw measurements are in [vision-placement.csv](vision-placement.csv) and [vision-resolution.csv](vision-resolution.csv).

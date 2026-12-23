"""Compare local Qwen projector placements with the actual speech workers active.

Run with the Studio stopped, the same CUDA library path as run.sh, and an unused
LLM_PORT. No microphone or speaker is opened. No input images are written.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import os
from pathlib import Path
import statistics
import subprocess
import threading
import time
import wave
from urllib.request import urlopen

import numpy as np

import studio
from dialogue import BASE, LocalBrain
from microphone import RATE, transcribe, warm_vad, warm_whisper
from vision import jpeg


def sample_gpu(process, samples):
    for line in process.stdout:
        used, free = map(int, line.strip().split(','))
        samples.append((time.monotonic(), used, free))


def speech_workload(audio):
    from faster_whisper.vad import get_vad_model
    get_vad_model()(np.pad(audio, (0, -len(audio) % 512)))
    return transcribe(audio)


def trial_image(index, edge):
    # Each high-contrast fixture is different to avoid image reuse across trials.
    colors = [('red', (0, 0, 230)), ('blue', (240, 0, 0)), ('green', (0, 160, 0)),
              ('yellow', (0, 230, 240)), ('purple', (160, 0, 160)), ('orange', (0, 128, 255))]
    expected, color = colors[index % len(colors)]
    frame = np.full((480, 640, 3), 245, dtype=np.uint8)
    x = 90 + (index * 23) % 140
    frame[95:380, x:x+300] = color
    return jpeg(frame, edge), expected


def benchmark(args, pool, audio, samples, writer):
    for mode in args.modes:
        os.environ['FACE_VISION'] = mode
        brain = LocalBrain()
        try:
            brain.ensure()
            if brain.child is None or brain.vision != (mode != 'off'):
                raise RuntimeError('Unexpected server or projector configuration')
            time.sleep(.8)
            idle = int(statistics.median(s[1] for s in samples[-5:]))
            for edge in ([0] if mode == 'off' else [0, *args.edges]):
                durations, peaks, minimum_free = [], [], []
                for i in range(args.runs + 1):
                    if edge:
                        image, expected = trial_image(i, edge)
                        question = 'What color is the rectangle? Give only the color.'
                    else:
                        image = None
                        expected = str(i + 6)
                        question = f'What is {i + 3} plus three? Give only the number.'
                    started = time.monotonic()
                    recognition = pool.submit(speech_workload, audio)
                    synthesis = pool.submit(studio.render_speech, 'How can I help you today?', 'af_heart', 1)
                    reply, _ = brain.answer('Mochi', [], question, image=image)
                    elapsed = round((time.monotonic() - started) * 1000)
                    if not recognition.result() or not synthesis.result():
                        raise RuntimeError('Speech workload did not finish')
                    time.sleep(.12)
                    window = [s for s in samples if s[0] >= started]
                    peak = max(s[1] for s in window)
                    free = min(s[2] for s in window)
                    writer.writerow([mode, edge, i, idle, peak, free, elapsed, expected, reply])
                    print(mode, edge, i, elapsed, 'ms', peak, 'MiB', free, 'free', reply, flush=True)
                    if i:
                        durations.append(elapsed)
                        peaks.append(peak)
                        minimum_free.append(free)
                print('SUMMARY', mode, edge, 'median_ms', statistics.median(durations),
                      'max_ms', max(durations), 'idle', idle, 'peak', max(peaks),
                      'min_free', min(minimum_free), flush=True)
        finally:
            brain.close()
            time.sleep(.8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runs', type=int, default=5)
    parser.add_argument('--modes', nargs='+', default=['off', 'gpu', 'cpu'], choices=['off','gpu','cpu'])
    parser.add_argument('--edges', type=int, nargs='+', default=[640])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        urlopen(BASE + '/health', timeout=1).close()
    except OSError as error:
        if not isinstance(getattr(error, 'reason', None), ConnectionRefusedError):
            raise
    else:
        raise SystemExit('Use a free LLM_PORT to avoid testing another process.')
    samples = []
    monitor = subprocess.Popen(['nvidia-smi', '-i', '0', '--query-gpu=memory.used,memory.free',
                                '--format=csv,noheader,nounits', '-lms', '100'],
                               stdout=subprocess.PIPE, text=True)
    threading.Thread(target=sample_gpu, args=(monitor, samples), daemon=True).start()
    try:
        with ThreadPoolExecutor(max_workers=3) as pool, args.output.open('x', buffering=1) as out:
            jobs = [pool.submit(fn) for fn in (studio.warm_kokoro, warm_whisper, warm_vad)]
            for job in jobs:
                job.result()
            data = studio.render_speech('Please tell me the color of this object.', 'af_heart', 1)
            with wave.open(io.BytesIO(data)) as wav:
                pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2') / 32768.
                audio = np.interp(np.arange(0, len(pcm), wav.getframerate()/RATE), np.arange(len(pcm)), pcm)
            audio = audio.astype(np.float32)
            speech_workload(audio)
            writer = csv.writer(out, lineterminator='\n')
            writer.writerow(['projector','image_edge','trial','idle_MiB','peak_MiB','min_free_MiB',
                             'full_reply_ms','target','reply'])
            benchmark(args, pool, audio, samples, writer)
    finally:
        monitor.terminate()
        monitor.wait()
        if studio.worker is not None:
            studio.worker.terminate()
            studio.worker.wait()


if __name__ == '__main__':
    main()

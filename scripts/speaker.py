"""Play conversation replies on the robot without browser autoplay permissions."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import shutil
import subprocess
import time
import wave

RATE = 24000
FPS = 40


def devices():
    if not shutil.which('paplay'):
        return []
    try:
        default = subprocess.check_output(['pactl', 'get-default-sink'], text=True, timeout=1).strip()
        sinks = json.loads(subprocess.check_output(
            ['pactl', '-f', 'json', 'list', 'sinks'], text=True, timeout=1))
        outputs = [dict(id=s['name'], name=s['description'], default=s['name'] == default)
                   for s in sinks if s['name'] != 'auto_null']
        return sorted(outputs, key=lambda output: not output['default'])
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def decode(audio):
    """Return PCM and short RMS windows from the same Kokoro waveform."""
    import numpy as np

    with wave.open(io.BytesIO(audio)) as wav:
        if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) != (RATE, 2, 1):
            raise ValueError('Unexpected Kokoro audio format')
        pcm = wav.readframes(wav.getnframes())
    if not pcm:
        raise ValueError('Empty Kokoro audio')
    samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
    width = RATE // FPS
    frames = np.pad(samples, (0, -len(samples) % width)).reshape(-1, width)
    levels = np.sqrt(np.mean(frames ** 2, axis=1))
    return pcm, np.tanh(np.maximum(0, levels - .006) * 9).round(3).tolist()


def play(parts, render, send, cancelled, device=None):
    """Prepare one sentence ahead, withhold completion until the audio sink drains."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(render, parts[0])
        for index in range(len(parts)):
            pcm, levels = decode(pending.result())
            if cancelled():
                return
            command = ['paplay', '--raw', '--channels=1', '--format=s16le', f'--rate={RATE}',
                       '--latency-msec=40', '--client-name=Face Agent']
            if device:
                command.append('--device=' + device)
            # An anonymous memory file lets paplay read at its own pace. Polling
            # wait() stays cancellable without interrupting long writes to a pipe.
            with os.fdopen(os.memfd_create('face-voice'), 'w+b') as audio:
                audio.write(pcm)
                audio.seek(0)
                player = subprocess.Popen(command, stdin=audio)
            with player:
                try:
                    send(index=index, levels=levels, fps=FPS)
                    if index + 1 < len(parts):
                        pending = pool.submit(render, parts[index + 1])
                    deadline = time.monotonic() + len(pcm) / (RATE * 2) + 5
                    while not cancelled():
                        try:
                            player.wait(timeout=.1)
                            if player.returncode:
                                raise RuntimeError('Speaker disconnected')
                            break
                        except subprocess.TimeoutExpired:
                            if time.monotonic() > deadline:
                                raise RuntimeError('Speaker timed out')
                    else:
                        return
                finally:
                    if player.poll() is None:
                        player.kill()
            send(ended=index)
    send(done=True)

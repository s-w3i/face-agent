"""Linux Studio input. Keep audio in memory and recognize English offline."""
import json
import os
import select
import subprocess
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

MODEL = Path(__file__).resolve().parents[1] / 'models/whisper/base.en'
RATE = 16000
BLOCK = 4096  # 256 ms at 16 kHz


def microphones():
    def pactl(*args):
        return subprocess.check_output(['pactl', *args], text=True, timeout=2).strip()

    default = pactl('get-default-source')
    sources = json.loads(pactl('-f', 'json', 'list', 'sources'))
    devices = [dict(id=s['name'], name=s['description'], default=s['name'] == default)
               for s in sources if not s['name'].endswith('.monitor')]
    return sorted(devices, key=lambda device: not device['default'])


@lru_cache(maxsize=1)
def recognizer():
    from faster_whisper import WhisperModel
    for name in ('model.bin', 'tokenizer.json', 'config.json', 'vocabulary.txt'):
        if not (MODEL / name).is_file():
            raise FileNotFoundError(MODEL / name)

    def load(device, precision):
        model = WhisperModel(str(MODEL), device=device, compute_type=precision,
                             cpu_threads=4, local_files_only=True)
        if device == 'cuda' and model.model.compute_type != precision:
            raise RuntimeError(f'Unexpected GPU precision: {model.model.compute_type}')
        _warm_decoder(model)
        return model

    # Cache only a model that completed inference, including lazy CUDA initialization.
    try:
        return load('cuda', 'int8_float16')
    except (RuntimeError, ValueError, OSError, MemoryError) as error:
        print(f'Whisper GPU unavailable ({error}). Falling back to CPU INT8.', flush=True)
    return load('cpu', 'int8')


def warm_whisper():
    model = recognizer().model
    print(f'Whisper: {model.device} / {model.compute_type}', flush=True)
    return model.device


def _warm_decoder(model):
    import numpy as np

    # Silence must reach the decoder. VAD would discard it before inference.
    segments, _ = model.transcribe(np.zeros(RATE, dtype=np.float32),
                                   language='en', beam_size=1, temperature=0,
                                   condition_on_previous_text=False, vad_filter=False)
    list(segments)  # Faster-Whisper defers inference until iteration.


def warm_vad():
    import numpy as np
    from faster_whisper.vad import get_vad_model

    scores = get_vad_model()(np.zeros(BLOCK * 4, dtype=np.float32))
    if not scores.size or not np.isfinite(scores).all():
        raise RuntimeError('Silero returned invalid speech probabilities')


def transcribe(audio, hotwords=None, *, preview=False):
    # Live previews are already speech-gated. Avoid retries on unfinished words.
    options = dict(vad_filter=False, temperature=0) if preview else dict(vad_filter=True)
    segments, _ = recognizer().transcribe(audio, language='en', beam_size=1,
                                         condition_on_previous_text=False,
                                         hotwords=hotwords, **options)
    return ''.join(segment.text for segment in segments).strip()


def capture(device, stopped):
    command = ['parec', '--device=' + device, '--raw', '--format=s16le',
               f'--rate={RATE}', '--channels=1', '--latency-msec=50', '--client-name=Dots Studio']
    with subprocess.Popen(command, stdout=subprocess.PIPE, bufsize=0) as recorder:
        try:
            buffer = bytearray()
            while not stopped.is_set():
                if not select.select([recorder.stdout], [], [], 0.3)[0]:
                    yield b''
                    continue
                chunk = os.read(recorder.stdout.fileno(), BLOCK * 2 - len(buffer))
                if not chunk:
                    raise RuntimeError('Microphone stream ended')
                buffer.extend(chunk)
                if len(buffer) == BLOCK * 2:
                    yield bytes(buffer)
                    buffer.clear()
            if buffer:
                yield bytes(buffer)
        finally:
            recorder.terminate()


def listen(device, stopped, send, input_turn=lambda: 0, hotwords=None, previews_enabled=lambda: True):
    import numpy as np
    from faster_whisper.vad import get_vad_model

    vad = get_vad_model()
    # Score the newest block with recent context. Keep a short lead-in for soft onsets.
    recent = np.zeros(BLOCK * 4, dtype=np.float32)
    phrase = []
    phrase_hints = None
    quiet = 0
    pending = deque()
    preview = None
    previous = ''
    with ThreadPoolExecutor(max_workers=1) as pool:
        recognizer()
        if stopped.is_set():
            return
        send(status='Listening')
        turn = input_turn()
        for raw in capture(device, stopped):
            current = input_turn()
            if current != turn or current is None:
                if preview is not None:
                    preview.cancel()
                    preview = None
                previous = ''
                for result in pending:
                    result.cancel()
                pending.clear()
                phrase.clear()
                recent.fill(0)
                quiet = 0
                turn = current
                if turn is None:
                    continue
            while pending and pending[0].done():
                send(text=pending.popleft().result())
            if preview is not None and preview.done():
                draft = preview.result()
                preview = None
                if draft and draft != previous and previews_enabled() and input_turn() == turn:
                    send(partial=draft)
                    previous = draft
            if not raw:
                send(status='Waiting for audio')
                continue
            block = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768
            recent = np.roll(recent, -BLOCK)
            recent[-BLOCK:] = np.pad(block, (0, BLOCK - len(block)))
            voiced = vad(recent.copy())[-(BLOCK // 512):].max() >= 0.5
            if voiced and not phrase:
                # Use the same context for every draft and the final decode.
                phrase_hints = hotwords() if callable(hotwords) else hotwords
                phrase.append(recent[:-BLOCK])
            if phrase:
                phrase.append(block)
                quiet = 0 if voiced else quiet + 1
                if quiet >= 3 or len(phrase) >= 110:
                    if preview is not None:
                        preview.cancel()
                        preview = None
                    previous = ''
                    if len(pending) >= 3:
                        raise RuntimeError('Transcription backlog')
                    pending.append(pool.submit(transcribe, np.concatenate(phrase), phrase_hints))
                    phrase.clear()
                    recent.fill(0)
                elif (preview is None and not pending and previews_enabled()
                      and (len(phrase) - 1) % 2 == 0 and quiet < 2):
                    # Re-decode the growing utterance every two blocks (512 ms).
                    # Skip a preview if the worker is busy so finals never queue behind drafts.
                    preview = pool.submit(transcribe, np.concatenate(phrase), phrase_hints, preview=True)
            send(speech_pending=bool(phrase or pending),
                 status='Hearing speech' if phrase else 'Transcribing…' if pending else 'Listening',
                 level=min(1.0, float(np.sqrt(np.mean(block ** 2))) * 10))
        if phrase:
            pending.append(pool.submit(transcribe, np.concatenate(phrase), phrase_hints))
        for result in pending:
            send(text=result.result())

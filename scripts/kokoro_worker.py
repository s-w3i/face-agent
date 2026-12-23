"""Run inside the local Kokoro environment and keep its model warm between requests."""
import io
import json
import os
from pathlib import Path
import sys
import traceback

# Reserve stdout for length-prefixed WAV responses, including during library imports.
output = sys.stdout.buffer
sys.stdout = sys.stderr
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'

import numpy as np
import soundfile as sf
import torch
from kokoro import KModel, KPipeline

models = Path(__file__).resolve().parents[1] / 'models' / 'kokoro'
torch.set_num_threads(4)
device = 'cuda' if torch.cuda.is_available() else 'cpu'
model = KModel(repo_id='hexgrad/Kokoro-82M', config=str(models / 'config.json'),
               model=str(models / 'kokoro-v1_0.pth')).to(device).eval()
pipeline = KPipeline(lang_code='a', repo_id='hexgrad/Kokoro-82M', model=model)


@torch.inference_mode()
def synthesize(text, voice, speed):
    path = models / 'voices' / (voice + '.pt')
    chunks = [part.audio.cpu().numpy() for part in pipeline(text, voice=str(path), speed=speed)
              if part.audio is not None and part.audio.numel()]
    if not chunks:
        return b''
    samples = np.concatenate(chunks)
    if not np.isfinite(samples).all() or not samples.any():
        return b''
    wav = io.BytesIO()
    sf.write(wav, samples, 24000, format='WAV', subtype='PCM_16')
    return wav.getvalue()


for line in sys.stdin:
    try:
        audio = synthesize(**json.loads(line))
    except Exception:
        traceback.print_exc()
        audio = b''
    output.write(len(audio).to_bytes(4, 'big'))
    output.write(audio)
    output.flush()

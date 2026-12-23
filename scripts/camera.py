"""Enumerate Linux video capture devices without starting a video stream."""
from collections import Counter
from pathlib import Path
import subprocess


def cameras():
    devices = {}
    for device in sorted(Path('/dev').glob('video[0-9]*'), key=lambda path: int(path.name[5:])):
        info = subprocess.run(['udevadm', 'info', '-q', 'property', str(device)],
                              capture_output=True, text=True)
        properties = dict(line.split('=', 1) for line in info.stdout.splitlines() if '=' in line)
        if ':capture:' not in properties.get('ID_V4L_CAPABILITIES', ''):
            continue
        name = properties.get('ID_MODEL', '').replace('_', ' ')
        devices[device.name[5:]] = name or properties.get('ID_V4L_PRODUCT') or 'Camera'

    counts = Counter(devices.values())
    return [{'id': key, 'name': name if counts[name] == 1 else f'{name} ({key})'}
            for key, name in devices.items()]


def webcam_frames(index):
    import cv2

    camera = cv2.VideoCapture(index, cv2.CAP_V4L2)
    try:
        if not camera.isOpened():
            raise RuntimeError(f'Cannot open camera {index}')
        while True:
            ok, image = camera.read()
            if not ok:
                raise RuntimeError('Camera disconnected')
            yield image
    finally:
        camera.release()

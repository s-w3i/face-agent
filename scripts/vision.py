"""Request a new frame from the conversation's existing camera, only on demand."""
from concurrent.futures import Future, TimeoutError
import threading


def jpeg(image, max_edge=512):
    import cv2
    height, width = image.shape[:2]
    scale = max_edge / max(height, width)
    if scale < 1:
        image = cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ValueError('Could not encode camera frame')
    return encoded.tobytes()


class Snapshot:
    """One pending consumer per session. Never keep an idle frame or a video buffer."""
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = None

    def take(self, timeout=3, *, max_edge=512):
        request = Future()
        with self.lock:
            self.pending = request
        try:
            frame = request.result(timeout=timeout)
            return jpeg(frame, max_edge) if frame is not None else None
        except TimeoutError:
            return None
        finally:
            with self.lock:
                if self.pending is request:
                    self.pending = None

    def offer(self, image):
        with self.lock:
            if self.pending is not None:
                self.pending.set_result(image)
                self.pending = None

"""Local character studio. Stream gaze and speech recognition on request."""
import argparse
import json
import signal
import subprocess
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from camera import cameras, webcam_frames
from conversation import Conversation, Event
from dialogue import LocalBrain, words
from microphone import listen, microphones, warm_vad, warm_whisper

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'dist'
camera_lock = threading.Lock()
mic_lock = threading.Lock()
mic_sessions = {}
conversations = {}
brain = LocalBrain()

speech_lock = threading.Lock()
worker = None


def render_speech(text, voice, speed):
    global worker
    with speech_lock:
        if worker is None or worker.poll() is not None:
            worker = subprocess.Popen(
                [ROOT / '.venv/bin/python', Path(__file__).resolve().with_name('kokoro_worker.py')],
                cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        request = json.dumps(dict(text=text, voice=voice, speed=speed))
        worker.stdin.write((request + '\n').encode())
        worker.stdin.flush()
        header = worker.stdout.read(4)
        if len(header) != 4:
            raise RuntimeError('Kokoro stopped before returning audio.')
        size = int.from_bytes(header, 'big')
        audio = worker.stdout.read(size)
        if len(audio) != size:
            raise RuntimeError('Incomplete Kokoro audio.')
        return audio


def warm_kokoro():
    # Exercise the persistent worker without sending any audio to the browser.
    for voice in ('af_heart', 'af_nova'):
        if not render_speech('Ready.', voice, 1.0):
            raise RuntimeError(f'Kokoro warm-up failed for {voice}')


class ModelStatus:
    def __init__(self):
        self.lock = threading.Lock()
        self.states = dict.fromkeys(('kokoro', 'whisper', 'silero'), 'warming')

    def warm(self, name, run):
        start = time.monotonic()
        try:
            result = run()
            state = 'ready'
        except Exception:
            traceback.print_exc()
            state = 'failed'
        with self.lock:
            if name == 'whisper' and state == 'ready' and result:
                self.states['whisper_device'] = result
            self.states[name] = state
        print(f'{name}: {state} ({time.monotonic() - start:.2f}s)', flush=True)

    def snapshot(self):
        with self.lock:
            if self.states['kokoro'] == 'ready' and worker is not None and worker.poll() is not None:
                self.states['kokoro'] = 'failed'
            return self.states.copy()


class Studio(SimpleHTTPRequestHandler):
    def do_POST(self):
        if self.headers.get('Sec-Fetch-Site') != 'same-origin':
            return self.send_error(403)
        request = urlsplit(self.path)
        if request.path == '/played':
            params = parse_qs(request.query)
            session = conversations.get(params.get('session', [''])[0])
            try:
                turn = int(params['turn'][0])
            except (KeyError, ValueError):
                return self.send_error(400)
            if session is None:
                return self.send_error(409)
            session.events.put(Event('played', turn))
            self.send_response(204)
            self.end_headers()
            return
        if request.path == '/stop-mic':
            session = parse_qs(request.query).get('session', [''])[0]
            stopped = mic_sessions.get(session)
            if stopped:
                stopped.set()
            self.send_response(204)
            self.end_headers()
            return
        if self.path != '/speech':
            return self.send_error(404)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 8192:
                return self.send_error(413)
            data = json.loads(self.rfile.read(size))
            text = data['text'].strip()
            voice = data['voice']
            speed = float(data['speed'])
            if not 1 <= len(text) <= 500 or voice not in ('af_heart', 'af_nova') or not 0.5 <= speed <= 2:
                return self.send_error(400)
        except (AttributeError, ValueError, TypeError, KeyError):
            return self.send_error(400)
        if self.server.models.snapshot()['kokoro'] != 'ready':
            return self.send_error(503, 'Kokoro is not ready')
        try:
            audio = render_speech(text, voice, speed)
        except (RuntimeError, OSError) as error:
            self.log_error('%s', error)
            return self.send_error(503)
        if not audio:
            return self.send_error(422)
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'audio/wav')
            self.send_header('Content-Length', str(len(audio)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(audio)
        except ConnectionError:
            pass

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def end_headers(self):
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        super().end_headers()

    def send_event(self, **data):
        self.wfile.write(f'data: {json.dumps(data)}\n\n'.encode())

    def do_GET(self):
        request = urlsplit(self.path)
        endpoints = {'/cameras': cameras, '/microphones': microphones,
                     '/model-status': self.server.models.snapshot}
        if request.path not in endpoints and request.path not in ('/gaze', '/listen', '/conversation-events'):
            return super().do_GET()
        if self.headers.get('Sec-Fetch-Site') != 'same-origin':
            return self.send_error(403)
        if request.path in endpoints:
            try:
                data = json.dumps(endpoints[request.path]()).encode()
            except (OSError, subprocess.SubprocessError, ValueError) as error:
                self.log_error('%s', error)
                return self.send_error(503)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)
            return
        selected = parse_qs(request.query).get('camera', [''])[0]
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if request.path == '/conversation-events':
            return self.conversation(parse_qs(request.query))
        if request.path == '/listen':
            return self.listen_mic(parse_qs(request.query))
        if not camera_lock.acquire(timeout=1):
            return self.send_event(error='Camera in use')
        try:
            if not any(device['id'] == selected for device in cameras()):
                return self.send_event(error='Selected camera disconnected')
            self.track(int(selected))
        except ConnectionError:
            pass
        except Exception as error:
            self.log_error('%s', error)
            self.send_event(error='Camera unavailable. Check the Studio terminal.')
        finally:
            camera_lock.release()

    def conversation(self, params):
        name = params.get('name', [''])[0].strip()
        session = params.get('session', [''])[0]
        mic = params.get('mic', [''])[0]
        if (self.headers.get('Accept') != 'text/event-stream' or not session or
                not words(name) or len(name) > 64):
            return self.send_event(error='Choose a spoken character name in Studio.')
        if not mic_lock.acquire(timeout=2):
            return self.send_event(error='Microphone in use. Stop the Studio microphone or close the other display.')
        try:
            states = self.server.models.snapshot()
            if any(states[key] != 'ready' for key in ('kokoro', 'whisper', 'silero')):
                return self.send_event(error='Speech models unavailable. Check the Studio terminal.')
            brain.ensure()
            if not any(m['id'] == mic for m in microphones()):
                return self.send_event(error='Microphone disconnected.')
            dialogue = Conversation(name, self.send_event, brain)
            conversations[session] = dialogue
            dialogue.run(mic)
        except ConnectionError:
            pass
        except Exception as error:
            self.log_error('%s', error)
            self.send_event(error=str(error) if isinstance(error, RuntimeError)
                            else 'Could not start the conversation. Check the terminal.')
        finally:
            conversations.pop(session, None)
            mic_lock.release()

    def listen_mic(self, params):
        session = params.get('session', [''])[0]
        device = params.get('mic', [''])[0]
        if self.headers.get('Accept') != 'text/event-stream':
            return self.send_event(error='Start the microphone from Studio.')
        states = self.server.models.snapshot()
        if states['whisper'] != 'ready' or states['silero'] != 'ready':
            return self.send_event(error='Speech recognition is not ready.')
        if not session or not mic_lock.acquire(timeout=2):
            return self.send_event(error='Microphone busy. Try again.')
        stopped = mic_sessions[session] = threading.Event()
        try:
            if not any(m['id'] == device for m in microphones()):
                return self.send_event(error='Selected microphone disconnected.')
            self.send_event(status='Starting microphone…', ready=True)
            listen(device, stopped, self.send_event)
            self.send_event(done=True)
        except ConnectionError:
            pass
        except Exception as error:
            self.log_error('%s', error)
            self.send_event(error='Microphone or Whisper unavailable. Check the Studio terminal.')
        finally:
            del mic_sessions[session]
            mic_lock.release()

    def track(self, index):
        from human_tracker import PersonTracker, Vision
        from setup_tracking import ensure_models

        options = self.server.options
        tracker = PersonTracker(Vision(*ensure_models()), mirror=options.mirror)
        with closing(webcam_frames(index)) as frames:
            for image in frames:
                packet = tracker.process(image, time.monotonic())
                self.send_event(status=tracker.state, **packet)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=5173)
    parser.add_argument('--mirror', action=argparse.BooleanOptionalAction, default=True)
    options = parser.parse_args()
    if not (DIST / 'index.html').exists():
        parser.error('Build the Studio with pnpm build first.')
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with ThreadingHTTPServer(('127.0.0.1', options.port), Studio) as server:
        server.options = options
        server.models = ModelStatus()
        print(f'Studio at http://127.0.0.1:{server.server_port}', flush=True)
        try:
            with ThreadPoolExecutor(max_workers=3, thread_name_prefix='warmup') as pool:
                pool.submit(server.models.warm, 'kokoro', warm_kokoro)
                pool.submit(server.models.warm, 'whisper', warm_whisper)
                pool.submit(server.models.warm, 'silero', warm_vad)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            brain.close()
            if worker is not None:
                worker.terminate()
                worker.wait()

"""Local character studio. Stream gaze and speech recognition on request."""
import argparse
import json
import os
import secrets
import sys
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

import speaker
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
stopping = threading.Event()


def render_speech(text, voice, speed):
    global worker
    with speech_lock:
        if stopping.is_set():
            raise RuntimeError("Agent stopping")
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
        if request.path == '/restart-agent':
            if self.headers.get('X-Agent-Instance') != self.server.instance:
                return self.send_error(409, 'Agent instance changed')
            if not self.server.restart.acquire(blocking=False):
                return self.send_error(409, 'Restart already requested')
            try:
                self.send_response(202)
                self.end_headers()
            finally:
                # shutdown must run outside the serve_forever thread.
                self.server.shutdown()
            return
        if request.path == '/agent-microphone':
            params = parse_qs(request.query)
            session = conversations.get(params.get('session', [''])[0])
            device = params.get('mic', [''])[0]
            if session is None or session.stopped.is_set():
                return self.send_error(409)
            try:
                if not any(m['id'] == device for m in microphones()):
                    return self.send_error(400)
            except (OSError, subprocess.SubprocessError, ValueError):
                return self.send_error(503)
            session.change_microphone(device)
            self.send_response(204)
            self.end_headers()
            return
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
        if request.path not in ('/speech', '/agent-speech'):
            return self.send_error(404)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 8192:
                return self.send_error(413)
            data = json.loads(self.rfile.read(size))
            if request.path == '/agent-speech':
                parts = data['parts']
                if (not isinstance(parts, list) or not parts or
                        not all(isinstance(part, str) and part.strip() for part in parts)):
                    return self.send_error(400)
                text = ' '.join(parts)
            else:
                text = data['text'].strip()
            voice = data['voice']
            speed = float(data['speed'])
            if not 1 <= len(text) <= 500 or voice not in ('af_heart', 'af_nova') or not 0.5 <= speed <= 2:
                return self.send_error(400)
        except (AttributeError, ValueError, TypeError, KeyError):
            return self.send_error(400)
        if self.server.models.snapshot()['kokoro'] != 'ready':
            return self.send_error(503, 'Kokoro is not ready')
        if request.path == '/agent-speech':
            return self.play_reply(data, parts, voice, speed)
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

    def play_reply(self, data, parts, voice, speed):
        session = conversations.get(str(data.get('session')))
        turn = data.get('turn')
        if not session or not session.speaker_lock.acquire(blocking=False):
            return self.send_error(409)

        def cancelled():
            return (stopping.is_set() or session.stopped.is_set() or session.turn != turn
                    or session.state != 'preparing')

        def send(**packet):
            self.wfile.write((json.dumps(packet) + '\n').encode())

        try:
            # Only play this live turn's reply, never arbitrary text on the host.
            if cancelled() or not session.reply or ' '.join(parts).split() != session.reply.split():
                return self.send_error(409)
            device = data.get('speaker')
            if device and not any(s['id'] == device for s in speaker.devices()):
                device = None  # Fall back to the system output after a hot unplug.
            session.reply = None
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            speaker.play(parts, lambda part: render_speech(part, voice, speed), send, cancelled, device)
        except ConnectionError:
            pass
        except Exception:
            traceback.print_exc()
            send(error='Voice playback failed. Check the speaker and Kokoro.')
        finally:
            session.speaker_lock.release()

    def agent_status(self):
        outputs = speaker.devices()
        qwen = brain.status()
        vision = qwen
        if qwen == 'ready':
            vision = 'offline' if not brain.vision else 'ready' if brain.vision_warmed else 'warming'
        return dict(instance=self.server.instance, models={**self.server.models.snapshot(),
                    'qwen': qwen, 'vision': vision}, speaker='ready' if outputs else 'unavailable',
                    speakers=outputs)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DIST), **kwargs)

    def end_headers(self):
        path = urlsplit(self.path).path
        if path == '/' or path.endswith('.html'):
            self.send_header('Cache-Control', 'no-store')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Embedder-Policy', 'require-corp')
        super().end_headers()

    def send_event(self, **data):
        self.wfile.write(f'data: {json.dumps(data)}\n\n'.encode())

    def do_GET(self):
        request = urlsplit(self.path)
        endpoints = {'/cameras': cameras, '/microphones': microphones,
                     '/model-status': self.server.models.snapshot,
                     '/agent-status': self.agent_status}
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
            session = conversations.get(parse_qs(request.query).get('session', [''])[0])
            self.track(int(selected), session)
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
            self.send_event(starting='Starting Qwen…')
            brain.ensure()
            if brain.vision and not brain.vision_warmed:
                self.send_event(starting='Warming up vision…')
                try:
                    brain.warm_vision()
                except Exception:
                    traceback.print_exc()
                    brain.vision = False  # Keep ordinary conversation available.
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

    def track(self, index, session=None):
        from human_tracker import PersonTracker, Vision
        from setup_tracking import ensure_models

        options = self.server.options
        tracker = PersonTracker(Vision(*ensure_models()), mirror=options.mirror)
        with closing(webcam_frames(index)) as frames:
            for image in frames:
                if session is not None:
                    if session.stopped.is_set() or session.state == 'sleeping':
                        return
                    session.snapshot.offer(image)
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
        server.instance = secrets.token_hex(16)
        server.restart = threading.Lock()
        server.options = options
        server.models = ModelStatus()
        print(f'Studio at http://127.0.0.1:{server.server_port}', flush=True)
        pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='warmup')
        try:
            pool.submit(server.models.warm, 'kokoro', warm_kokoro)
            pool.submit(server.models.warm, 'whisper', warm_whisper)
            pool.submit(server.models.warm, 'silero', warm_vad)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stopping.set()
            for session in list(conversations.values()):
                session.stopped.set()
            for stop in list(mic_sessions.values()):
                stop.set()
            pool.shutdown(wait=False, cancel_futures=True)
            brain.close()
            if worker is not None:
                worker.terminate()
                try:
                    worker.wait(3)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait()
    if server.restart.locked():
        # Recreate the interpreter, including all in-process CUDA and VAD state.
        os.execv(sys.executable, [sys.executable, *sys.argv])

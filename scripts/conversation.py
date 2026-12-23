"""One dialogue session per connected character display."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import queue
import threading
import time
import traceback

from dialogue import farewell, wake_request
from speech_context import recognition_hints
from vision import Snapshot
from microphone import listen

REPLY_WINDOW = 5.0


@dataclass(frozen=True)
class Event:
    kind: str
    turn: int
    value: object = None


class Conversation:
    def __init__(self, name, send, brain, clock=time.monotonic):
        self.name, self.send, self.brain, self.clock = name, send, brain, clock
        self.events = queue.Queue()
        self.stopped = threading.Event()
        self.capture_stop = threading.Event()
        self.mic = None
        self.turn = 0
        self.state = 'sleeping'
        self.history = []
        self.snapshot = Snapshot()
        self.reply = None
        self.speaker_lock = threading.Lock()
        self.speech_hints = name
        self.deadline = None
        self.ending = False
        self.hearing = False

    def input_turn(self):
        # Discard mic blocks during speech generation and playback, including pre-roll.
        return self.turn if self.state in ('sleeping', 'listening') else None

    def transition(self, state, **fields):
        self.state = state
        self.send(state=state, turn=self.turn, **fields)

    def sleep(self):
        self.turn += 1
        self.history.clear()
        self.reply = None
        self.speech_hints = self.name
        self.deadline = None
        self.hearing = self.ending = False
        self.transition('sleeping')

    def say(self, reply, end=False):
        self.reply = reply
        self.ending = end
        self.deadline = self.clock() + 90  # Bound a lost playback acknowledgment.
        self.transition('preparing', say=reply)

    def heard(self, text, pool):
        waking = self.state == 'sleeping'
        question = wake_request(text, self.name) if waking else text
        if question is None:
            return
        if not waking:
            self.send(heard=text)
        self.turn += 1
        self.deadline = None
        self.hearing = False
        self.transition('thinking')
        if not question:
            self.say("Hi! How can I help you?")
        elif farewell(question, self.name):
            self.say('Goodbye!', True)
        else:
            turn = self.turn
            context = list(self.history)
            def infer():
                try:
                    source = self.brain.choose_source(context, question)
                    if self.stopped.is_set() or turn != self.turn:
                        return
                    if source in ('look', 'read'):
                        self.events.put(Event('looking', turn))
                        reply, source = self.look(context, question, source)
                        end = False
                    else:
                        reply, end = self.brain.answer(self.name, context, question)
                    if waking:
                        reply = 'Hi! ' + reply
                    self.events.put(Event('answer', turn, (question, reply, end, source)))
                except Exception:
                    traceback.print_exc()
                    self.events.put(Event('failure', turn, 'Qwen unavailable. Check the local server.'))
            pool.submit(infer)

    def look(self, context, question, source):
        if not self.brain.vision:
            return "My image model isn't available right now.", 'talk'
        try:
            image = self.snapshot.take(max_edge=640 if source == 'read' else 512)
            if image is None or self.stopped.is_set():
                return "I couldn't get a camera picture. Could you check the camera?", 'talk'
            reply, _ = self.brain.answer(self.name, context, question, image=image)
            return reply, source
        except Exception:
            traceback.print_exc()
            return "I couldn't analyze that picture. Could you try again?", 'talk'

    def handle(self, event, pool):
        if event.kind == 'failure' and event.turn in (self.turn, -1):
            raise RuntimeError(event.value)
        if event.turn != self.turn:
            return
        if event.kind == 'voice' and self.state == 'listening':
            self.hearing = event.value
        elif event.kind == 'partial' and self.state == 'listening':
            self.send(partial=event.value)
        elif event.kind == 'text' and self.input_turn() is not None:
            self.hearing = False
            if event.value:
                self.heard(event.value, pool)
            elif self.state == 'listening':
                self.send(heard='')
        elif event.kind == 'looking' and self.state == 'thinking':
            self.transition('thinking', visual=True)
        elif event.kind == 'answer' and self.state == 'thinking':
            question, reply, end, source = event.value
            self.history.extend([dict(role='user', content=question),
                                 dict(role='assistant', content=reply, source=source)])
            # Keep complete pairs and leave ample room for the next turn.
            while len(self.history) > 10 or sum(len(m['content'].encode()) for m in self.history) > 2000:
                del self.history[:2]
            self.speech_hints = recognition_hints(self.name, self.history)
            self.say(reply, end)
        elif event.kind == 'played' and self.state == 'preparing':
            self.reply = None
            if self.ending:
                self.sleep()
            else:
                self.deadline = self.clock() + REPLY_WINDOW
                self.transition('listening')

    def tick(self):
        if self.deadline is not None and self.clock() >= self.deadline and not self.hearing:
            self.sleep()

    def change_microphone(self, device):
        # Stop only audio capture. Preserve history, playback and the active turn.
        self.mic = device
        self.capture_stop.set()
        self.events.put(Event('voice', self.turn, False))

    def run(self, mic):
        self.mic = mic

        def audio_event(**packet):
            if self.capture_stop.is_set():
                return
            turn = self.input_turn()
            if turn is None:
                return
            if 'text' in packet:
                self.events.put(Event('text', turn, packet['text']))
            elif 'partial' in packet:
                self.events.put(Event('partial', turn, packet['partial']))
            elif 'speech_pending' in packet:
                self.events.put(Event('voice', turn, packet['speech_pending']))

        def microphone():
            try:
                while True:
                    self.capture_stop.clear()
                    if self.stopped.is_set():
                        return
                    listen(self.mic, self.capture_stop, audio_event, self.input_turn,
                           hotwords=lambda: self.speech_hints,
                           previews_enabled=lambda: self.state == 'listening')
                    if not self.capture_stop.is_set():
                        raise RuntimeError('Microphone closed')
            except Exception:
                traceback.print_exc()
                self.events.put(Event('failure', -1, 'Microphone disconnected.'))

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.sleep()
            pool.submit(microphone)
            heartbeat = self.clock()
            try:
                while not self.stopped.is_set():
                    try:
                        self.handle(self.events.get(timeout=.05), pool)
                    except queue.Empty:
                        pass
                    self.tick()
                    if self.clock() >= heartbeat:
                        self.send(ping=True)
                        heartbeat = self.clock() + .5
            finally:
                self.stopped.set()
                self.snapshot.offer(None)
                self.capture_stop.set()

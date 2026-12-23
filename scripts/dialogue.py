"""Local conversational brain. No robot actions or tool credentials."""
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import unicodedata
from urllib.request import build_opener, ProxyHandler, Request

from speech_context import changes_topic, possible_reading

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get('LLM_PORT', '8080'))
BASE = f'http://127.0.0.1:{PORT}'
SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {'reply': {'type': 'string'}, 'end': {'type': 'boolean'}},
    'required': ['reply', 'end'],
}


def words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize('NFKC', text).casefold().replace('’', '').replace("'", ''))


def wake_request(text, name):
    """Return None without a wake phrase, '' for a greeting, or the remaining question."""
    parts = list(re.finditer(r'[^\W_]+', text))
    target = ''.join(words(name))
    if not target:
        return None
    for i, token in enumerate(parts):
        if token.group().casefold() != 'hi':
            continue
        matched = ''
        for part in parts[i + 1:]:
            matched += unicodedata.normalize('NFKC', part.group()).casefold()
            if matched == target:
                return re.sub(r'^[\W_]+', '', text[part.end():])
            if not target.startswith(matched):
                break
    return None


def farewell(text, name):
    tokens = words(text)
    suffix = words(name)
    if suffix and tokens[-len(suffix):] == suffix:
        tokens = tokens[:-len(suffix)]
    phrase = ' '.join(tokens)
    return bool(re.fullmatch(
        r'(?:(?:ok|okay|well|alright|thank you|thanks|please|and) )*'
        r'(?:bye(?: bye)?|good ?bye|good ?night|see you(?: later| soon| tomorrow)?|'
        r'go (?:back )?to sleep|stop(?: listening| talking)?|end (?:the |this )?conversation|'
        r'thats (?:it|all)(?: for now)?|nothing else|im done|no thanks|no thank you)'
        r'(?: (?:please|thanks|thank you|for now))*', phrase))


class LocalBrain:
    """Reuse the standalone llama.cpp server. Only stop a child we launched."""
    def __init__(self):
        self.child = None
        self.lock = threading.Lock()
        self.http = build_opener(ProxyHandler({}))

    def ensure(self):
        with self.lock:
            deadline = time.monotonic() + 90
            while True:
                try:
                    with self.http.open(BASE + '/health', timeout=2) as response:
                        if json.load(response).get('status') == 'ok':
                            return
                except OSError as error:
                    if isinstance(getattr(error, 'reason', None), ConnectionRefusedError):
                        if self.child is None:
                            self.child = subprocess.Popen([ROOT / 'run-llm.sh'], cwd=ROOT)
                    elif getattr(error, 'code', None) != 503:
                        raise
                if self.child and self.child.poll() is not None:
                    self.child = None
                    raise RuntimeError('Qwen exited during startup')
                if time.monotonic() >= deadline:
                    raise TimeoutError('Qwen startup timed out')
                time.sleep(.3)

    def close(self):
        if self.child and self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(5)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()

    def answer(self, name, history, text):
        system = (f'You are {name}, a friendly conversational assistant who can discuss any topic. '
                  'Talk naturally in English. Answer directly in one or two short spoken sentences, '
                  'under 35 words. No markdown, stage directions, emoji or lists. You cannot move, '
                  'see the environment or perform physical tasks. Never promise actions or claim live information. '
                  'Use earlier turns to interpret the latest speech transcript. Fix likely sound-alikes '
                  'using the previous question. If the meaning is unclear, ask a short clarification '
                  'question instead of guessing. Answer new topics directly without linking them to the old topic. '
                  'Return JSON with reply and end. Set end to true only if the user clearly ends '
                  'the conversation. In that case give a brief farewell without a question. '
                  'For questions, ordinary thanks, or a change of topic, set end to false.')
        if changes_topic(text):
            history = []
        latest = text
        hint = possible_reading(history, text)
        if hint:
            if text.endswith('?'):
                latest = f'(Heard "{text}". Likely intended wording follows.) {hint}'
            else:
                latest = (f'Speech recognition heard "{text}". Based on the previous exchange, '
                          f'ask a brief confirmation question about this likely meaning: {hint}')
        body = dict(model='qwen3.5-2b', temperature=0, max_tokens=140, stream=False,
                    response_format={'type': 'json_object', 'schema': SCHEMA},
                    messages=[dict(role='system', content=system), *history,
                              dict(role='user', content=latest)])
        req = Request(BASE + '/v1/chat/completions', json.dumps(body).encode(),
                      {'Content-Type': 'application/json'})
        with self.http.open(req, timeout=20) as response:
            result = json.loads(json.load(response)['choices'][0]['message']['content'])
        reply = result['reply'].strip()
        if not reply or len(reply) > 480 or type(result['end']) is not bool:
            raise ValueError('Invalid spoken response')
        # A clarification still needs a listening window, even on a bad end flag.
        return reply, result['end'] and not hint and not reply.endswith('?') and not text.endswith('?')

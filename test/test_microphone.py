import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import microphone


class MicrophoneTests(unittest.TestCase):
    def test_default_first_and_no_speaker_monitors(self):
        sources = [{'name': n, 'description': n} for n in ('usb', 'speakers.monitor', 'internal')]
        with patch('microphone.subprocess.check_output', side_effect=['internal\n', json.dumps(sources)]):
            devices = microphone.microphones()
        self.assertEqual([item['id'] for item in devices], ['internal', 'usb'])
        self.assertTrue(devices[0]['default'])

    def phrases(self, voiced):
        events = []
        blocks = [bytes(microphone.BLOCK * 2) for _ in voiced]
        blocks[-1] = bytes(400)
        with patch('microphone.capture', return_value=iter(blocks)), \
             patch('microphone.recognizer'), \
             patch('microphone.transcribe', return_value='hello'), \
             patch('faster_whisper.vad.get_vad_model') as vad:
            vad.return_value.side_effect = [np.full(8, v) for v in voiced]
            microphone.listen('test', threading.Event(), lambda **e: events.append(e))
        return [e['text'] for e in events if 'text' in e]

    def test_no_speech(self):
        self.assertEqual(self.phrases([0, 0, 0]), [])

    def test_pause_and_final_partial_phrase(self):
        self.assertEqual(self.phrases([1, 0, 0, 0, 1, 1]), ['hello', 'hello'])

    def test_hints_are_snapshotted_once_per_phrase(self):
        hints = iter(['Mochi', 'Mochi, Kyoto'])
        voiced = [1, 1, 0, 0, 0, 1]
        blocks = [bytes(microphone.BLOCK * 2) for _ in voiced]
        with patch('microphone.capture', return_value=iter(blocks)), \
             patch('microphone.recognizer'), \
             patch('microphone.transcribe', return_value='hello') as decode, \
             patch('faster_whisper.vad.get_vad_model') as vad:
            vad.return_value.side_effect = [np.full(8, v) for v in voiced]
            microphone.listen('test', threading.Event(), lambda **e: None, hotwords=lambda: next(hints))
        finals = [call.args[1] for call in decode.call_args_list if not call.kwargs.get('preview')]
        self.assertEqual(finals, ['Mochi', 'Mochi, Kyoto'])
        for call in decode.call_args_list:
            if call.kwargs.get('preview'):
                self.assertEqual(call.args[1], 'Mochi')

    def test_drafts_arrive_before_silence_and_never_replace_the_final(self):
        events = []
        ready = threading.Event()
        def decode(audio, hotwords, preview=False):
            if preview:
                ready.set()
                return 'preview'
            return 'final'

        def blocks():
            for i in range(7):
                if i == 3:
                    self.assertTrue(ready.wait(2))
                yield bytes(microphone.BLOCK * 2)

        with patch('microphone.capture', return_value=blocks()), \
             patch('microphone.recognizer'), \
             patch('microphone.transcribe', side_effect=decode), \
             patch('faster_whisper.vad.get_vad_model') as vad:
            vad.return_value.side_effect = [np.full(8, v) for v in [1, 1, 1, 1, 0, 0, 0]]
            microphone.listen('test', threading.Event(), lambda **e: events.append(e))
        captions = [e for e in events if 'partial' in e or 'text' in e]
        self.assertEqual(captions, [{'partial': 'preview'}, {'text': 'final'}])

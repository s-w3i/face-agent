from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dialogue import LocalBrain
from vision import Snapshot, jpeg


class VisionTests(unittest.TestCase):
    def test_decision_uses_context_and_no_images(self):
        brain = LocalBrain()
        brain.http = Mock()
        history = [dict(role='user', content='Is the lid open?'),
                   dict(role='assistant', content='It looks closed.', source='look')]
        for source in ['talk', 'look', 'read']:
            brain.http.open.return_value = io.BytesIO(json.dumps(dict(content=' ' + source)).encode())
            self.assertEqual(brain.choose_source(history, 'And now?'), source)
        request = brain.http.open.call_args.args[0]
        self.assertEqual(request.host.split(':')[0], '127.0.0.1')
        body = json.loads(request.data)
        self.assertEqual(body['n_predict'], 1)
        self.assertIn('Is the lid open?', body['prompt'])
        self.assertIn('It looks closed.', body['prompt'])
        self.assertIn('For a follow-up, use: look', body['prompt'])
        self.assertIn('And now?', body['prompt'])
        self.assertNotIn('image_url', body)

    def test_failed_or_unexpected_decision_never_requests_camera(self):
        brain = LocalBrain()
        brain.http = Mock()
        for data in [b'{"content":" look again"}', b'{"content":null}', b'[]', b'bad']:
            brain.http.open.return_value = io.BytesIO(data)
            self.assertEqual(brain.choose_source([], 'Use your camera.'), 'talk')
        brain.http.open.side_effect = TimeoutError()
        self.assertEqual(brain.choose_source([], 'Read this.'), 'talk')

    def test_only_first_new_frame_and_no_stale_reuse(self):
        snapshot = Snapshot()
        frame = np.zeros((16, 24, 3), np.uint8)
        snapshot.offer(frame)
        self.assertIsNone(snapshot.take(timeout=.001))
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(snapshot.take, 1)
            for _ in range(100):
                if snapshot.pending is not None:
                    break
                time.sleep(.002)
            snapshot.offer(frame + 255)
            snapshot.offer(frame)
            encoded = pending.result(timeout=2)
        self.assertIsNone(snapshot.pending)
        self.assertGreater(cv2.imdecode(np.frombuffer(encoded, np.uint8), 1).mean(), 250)
        self.assertIsNone(snapshot.take(timeout=.001))

    def test_limit_frame_size_and_keep_aspect_ratio(self):
        encoded = jpeg(np.zeros((1080, 1920, 3), np.uint8), max_edge=640)
        self.assertEqual(cv2.imdecode(np.frombuffer(encoded, np.uint8), 1).shape[:2], (360, 640))

    def test_one_local_image_and_no_false_farewell(self):
        brain = LocalBrain()
        brain.http = Mock()
        content = json.dumps(dict(reply='A green mug.', end=True))
        brain.http.open.return_value = io.BytesIO(json.dumps(
            dict(choices=[dict(message=dict(content=content))])).encode())
        history = [dict(role='user', content='Hello'), dict(role='assistant', content='Hello!')]
        annotated = [history[0], dict(history[1], source='talk')]
        result = brain.answer('Mochi', annotated, 'What is this?', image=b'jpeg')
        self.assertEqual(result, ('A green mug.', False))
        request = brain.http.open.call_args.args[0]
        self.assertEqual(request.host.split(':')[0], '127.0.0.1')
        body = json.loads(request.data)
        messages = body['messages']
        self.assertEqual(messages[1:-1], history)
        parts = messages[-1]['content']
        self.assertEqual([p['type'] for p in parts], ['image_url', 'text'])
        self.assertTrue(parts[0]['image_url']['url'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(parts[1]['text'], 'What is this?')

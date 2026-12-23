from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import microphone
import studio


class WarmupTests(unittest.TestCase):
    @patch('studio.render_speech', return_value=b'wav')
    def test_kokoro_warms_both_voices(self, render):
        studio.warm_kokoro()
        self.assertEqual([c.args[1] for c in render.call_args_list], ['af_heart', 'af_nova'])

    @patch('faster_whisper.WhisperModel')
    def test_whisper_consumes_lazy_segments_without_filtering_silence(self, model):
        segments = iter(['segment'])
        model.return_value.transcribe.return_value = segments, None
        model.return_value.model.compute_type = 'int8_float16'
        model.return_value.model.device = 'cuda'
        self.addCleanup(microphone.recognizer.cache_clear)
        self.assertEqual(microphone.warm_whisper(), 'cuda')
        self.assertIs(microphone.recognizer(), model.return_value)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.kwargs['device'], 'cuda')
        self.assertEqual(model.call_args.kwargs['compute_type'], 'int8_float16')
        self.assertEqual(list(segments), [])
        call = model.return_value.transcribe.call_args
        self.assertFalse(call.kwargs['vad_filter'])
        self.assertFalse(call.args[0].any())

    @patch('faster_whisper.WhisperModel')
    def test_gpu_failure_during_warmup_caches_cpu(self, model):
        self.addCleanup(microphone.recognizer.cache_clear)
        model.return_value.model.compute_type = 'int8_float16'
        model.return_value.transcribe.side_effect = [RuntimeError('CUDA unavailable'), (iter([]), None)]
        microphone.recognizer()
        microphone.recognizer()
        self.assertEqual([(c.kwargs['device'], c.kwargs['compute_type'])
                          for c in model.call_args_list], [('cuda', 'int8_float16'), ('cpu', 'int8')])

    @patch('faster_whisper.vad.get_vad_model')
    def test_silero_rejects_invalid_scores(self, vad):
        vad.return_value.return_value = np.array([np.nan])
        with self.assertRaises(RuntimeError):
            microphone.warm_vad()

    @patch('studio.traceback.print_exc')
    def test_failure_does_not_affect_other_models(self, report):
        models = studio.ModelStatus()
        models.warm('whisper', lambda: None)
        with patch('studio.render_speech', return_value=b''):
            models.warm('kokoro', studio.warm_kokoro)
        report.assert_called_once()
        self.assertEqual(models.snapshot(), dict(kokoro='failed', whisper='ready', silero='warming'))

import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from dialogue import LocalBrain
from speech_context import changes_topic, possible_reading, recognition_hints


def exchange(question, reply):
    return [dict(role='user', content=question), dict(role='assistant', content=reply)]


class SpeechContextTests(unittest.TestCase):
    def test_recent_vocabulary_prioritizes_choices(self):
        history = (exchange('Tell me about Saturn.', 'It has rings.') +
                   exchange('I want tea.', 'What kind of tea?') +
                   exchange('What are the options?', 'Would you prefer jasmine or oolong?'))
        hints = recognition_hints('Mochi', history)
        self.assertTrue(hints.startswith('Mochi, oolong, jasmine'))
        self.assertEqual(hints.count('tea'), 1)
        self.assertNotIn('Saturn', hints)
        self.assertLessEqual(len(hints), 100)
        self.assertEqual(recognition_hints('Mochi', []), 'Mochi')

    def test_same_sound_different_context(self):
        recipe = exchange('Help me bake bread.', 'Start with flour and water.')
        garden = exchange('Tell me about plants.', 'What is your favorite flower?')
        self.assertEqual(possible_reading(recipe, 'How much flower?'), 'How much flour?')
        self.assertIsNone(possible_reading(garden, 'How much flower?'))
        self.assertIsNone(possible_reading(recipe + garden, 'How much flower?'))
        self.assertIsNone(possible_reading([], 'How much flower?'))

    def test_word_boundaries_and_short_answers(self):
        for question, heard, hint in [
                ('Tokyo or Kyoto?', 'Key auto.', 'Kyoto.'),
                ('Would you like hot tea or iced tea?', 'Eyes tea please.', 'iced tea please.'),
                ('Do you like mango juice?', 'Spell man go.', 'Spell mango.'),
                ('Which color, red or blue?', 'Blew.', 'blue.')]:
            with self.subTest(heard=heard):
                self.assertEqual(possible_reading(exchange('Help me choose.', question), heard), hint)

    def test_no_suggestion_for_corrections_or_conflicting_options(self):
        history = exchange('Bread', 'Try flour.')
        for text in ('No, flower.', 'I meant flower.', 'Not flour.', 'Actually, a flower.',
                     'I don’t want a flower.', 'Tell me about space.'):
            self.assertIsNone(possible_reading(history, text))
        self.assertIsNone(possible_reading(exchange('A pear?', 'A pair?'), 'Pare.'))

    def test_new_subject_and_references(self):
        self.assertTrue(changes_topic('New topic. What are black holes?'))
        self.assertTrue(changes_topic('Actually, tell me about Rome.'))
        self.assertFalse(changes_topic('Actually, tell me about that one.'))
        self.assertFalse(changes_topic('Tell me more about them.'))

    def test_one_request_with_original_and_hint_keeps_clarification_open(self):
        brain = LocalBrain()
        history = exchange('I like tea.', 'Hot tea or iced tea?')
        content = json.dumps(dict(reply='Did you mean iced tea?', end=True))
        data = json.dumps(dict(choices=[dict(message=dict(content=content))]))
        brain.http = Mock()
        brain.http.open.return_value = io.BytesIO(data.encode())
        self.assertEqual(brain.answer('Mochi', history, 'Eyes tea.'), ('Did you mean iced tea?', False))
        brain.http.open.assert_called_once()
        body = json.loads(brain.http.open.call_args.args[0].data)
        self.assertEqual(body['messages'][1:-1], history)
        self.assertIn('Eyes tea.', body['messages'][-1]['content'])
        self.assertIn('iced tea', body['messages'][-1]['content'])

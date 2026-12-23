from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from conversation import Conversation, Event
from dialogue import farewell, wake_request


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.sent = []
        self.brain = Mock()
        self.pool = Mock()
        self.pool.submit.side_effect = lambda fn: fn()
        self.chat = Conversation('Mochi', lambda **event: self.sent.append(event),
                                 self.brain, lambda: self.now)
        self.chat.sleep()

    def event(self, kind, value=None):
        self.chat.handle(Event(kind, self.chat.turn, value), self.pool)

    def wake(self):
        self.event('text', 'HI, Mochi!')
        self.event('played')

    def answer(self, text, reply, end=False):
        self.brain.answer.return_value = reply, end
        self.event('text', text)
        self.chat.handle(self.chat.events.get_nowait(), self.pool)
        self.event('played')

    def test_wake_matching(self):
        for text in ['HI! mOcHi...', 'hi, mo-chi', 'Hi … MOCHI!']:
            self.assertEqual(wake_request(text, 'Mochi'), '')
        for text in ['high mochi', 'Mochi', 'hi Mochiko', 'sushi Mochi', 'hi there mochi']:
            self.assertIsNone(wake_request(text, 'Mochi'))
        self.assertEqual(wake_request('Hi, Hana Chan! What time is it?', 'Hana-Chan'), 'What time is it?')

    def test_unrelated_speech_cannot_wake(self):
        self.event('text', 'What is your name?')
        self.assertEqual(self.chat.state, 'sleeping')
        self.brain.answer.assert_not_called()

    def test_sleep_hides_ambient_and_wake_transcripts(self):
        self.event('partial', 'Background')
        self.event('text', 'Background speech')
        self.event('text', 'Hi Mochi')
        self.assertFalse(any('heard' in item or 'partial' in item for item in self.sent))
        self.assertEqual(self.chat.state, 'preparing')

    def test_drafts_only_update_the_current_listening_caption(self):
        self.wake()
        turn = self.chat.turn
        self.event('partial', 'Goodbye')
        self.assertEqual(self.sent[-1], {'partial': 'Goodbye'})
        self.assertEqual(self.chat.state, 'listening')
        self.assertEqual(self.chat.history, [])
        self.brain.answer.assert_not_called()
        self.answer('What does goodbye mean?', 'It is a farewell.')
        count = len(self.sent)
        self.chat.handle(Event('partial', turn, 'old transcript'), self.pool)
        self.assertEqual(len(self.sent), count)
        self.assertEqual(self.brain.answer.call_count, 1)

    def test_timeout_only_after_matching_playback(self):
        self.event('text', 'hi mochi')
        self.assertIn('Hi', self.sent[-1]['say'])
        self.assertIsNone(self.chat.input_turn())
        self.chat.handle(Event('played', self.chat.turn - 1), self.pool)
        self.now = 12
        self.chat.tick()
        self.assertEqual(self.chat.state, 'preparing')
        self.event('played')
        self.now += 4.99
        self.chat.tick()
        self.assertEqual(self.chat.state, 'listening')
        self.now = 17
        self.chat.tick()
        self.assertEqual(self.chat.state, 'sleeping')

    def test_voice_started_before_deadline_and_still_decoding(self):
        self.wake()
        self.now = 4.9
        self.event('voice', True)
        self.now = 10
        self.chat.tick()
        self.assertEqual(self.chat.state, 'listening')
        self.answer('Hello there', 'Hello!')
        self.assertEqual(self.chat.deadline, 15)
        self.event('voice', True)
        self.now = 16
        self.event('text', '')
        self.chat.tick()
        self.assertEqual(self.chat.state, 'sleeping')

    def test_context_and_indirect_farewell(self):
        self.answer('Hi Mochi, I am Sam.', 'Nice to meet you.')
        self.brain.answer.assert_called_once_with('Mochi', [], 'I am Sam.')
        self.assertEqual(self.chat.history[-1]['content'], 'Hi! Nice to meet you.')
        self.answer('I need to leave now.', 'See you, Sam!', True)
        self.assertEqual(self.brain.answer.call_args.args[1][0]['content'], 'I am Sam.')
        self.assertFalse(self.chat.history)
        self.assertEqual(self.chat.state, 'sleeping')

    def test_speech_hints_follow_completed_turns_and_clear_on_sleep(self):
        self.wake()
        self.event('partial', 'Jasmine')
        self.assertEqual(self.chat.speech_hints, 'Mochi')
        self.answer('How about tea?', 'Would you like jasmine or oolong?')
        self.assertIn('jasmine', self.chat.speech_hints)
        self.assertIn('oolong', self.chat.speech_hints)
        self.now = 5
        self.chat.tick()
        self.assertEqual(self.chat.speech_hints, 'Mochi')
        self.assertEqual(self.chat.history, [])
        self.wake()
        self.answer('What did we discuss?', 'What would you like to talk about?')
        self.brain.answer.assert_called_with('Mochi', [], 'What did we discuss?')

    def test_explicit_farewell(self):
        for text in ['Bye, Mochi!', 'Thanks, that’s all.', 'Please go back to sleep.', 'GOOD-BYE!']:
            self.assertTrue(farewell(text, 'Mochi'))
        self.assertFalse(farewell('What does goodbye mean?', 'Mochi'))
        self.wake()
        self.event('text', 'See you later!')
        self.assertEqual(self.sent[-1]['say'], 'Goodbye!')
        self.event('played')
        self.assertEqual(self.chat.state, 'sleeping')
        self.brain.answer.assert_not_called()

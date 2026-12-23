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
        self.brain.choose_source.return_value = 'talk'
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
        while not self.chat.events.empty():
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
        self.brain.choose_source.assert_not_called()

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

    def test_only_visual_finals_receive_an_image(self):
        self.chat.snapshot.take = Mock(side_effect=[b'first', b'second'])
        self.brain.vision = True
        self.wake()
        self.event('partial', 'What can you see?')
        self.brain.choose_source.assert_not_called()
        self.brain.choose_source.side_effect = ['talk', 'look', 'read', 'talk']
        self.answer('What is your name?', 'Mochi.')
        self.chat.snapshot.take.assert_not_called()
        self.answer('What am I holding?', 'A bottle.', True)
        self.chat.snapshot.take.assert_called_once_with(max_edge=512)
        self.assertTrue(any(event.get('visual') for event in self.sent))
        self.assertEqual(self.brain.answer.call_args.kwargs['image'], b'first')
        self.assertEqual(self.chat.state, 'listening')
        self.answer('How about now?', 'A pen.')
        history, text = self.brain.choose_source.call_args.args
        self.assertEqual(text, 'How about now?')
        self.assertEqual(history[-1], dict(role='assistant', content='A bottle.', source='look'))
        self.chat.snapshot.take.assert_called_with(max_edge=640)
        self.assertEqual(self.brain.answer.call_args.kwargs['image'], b'second')
        self.assertTrue(all(isinstance(m['content'], str) for m in self.chat.history))
        self.chat.sleep()
        self.wake()
        self.answer('How about now?', 'What would you like to know?')
        self.brain.choose_source.assert_called_with([], 'How about now?')
        self.assertEqual(self.chat.snapshot.take.call_count, 2)

    def test_source_is_decided_by_model_even_for_explicit_visual_words(self):
        self.chat.snapshot.take = Mock()
        self.wake()
        self.answer('What am I holding?', 'Could you tell me more?')
        self.chat.snapshot.take.assert_not_called()
        self.assertFalse(any(event.get('visual') for event in self.sent))

    def test_cancel_during_decision_does_not_take_photo(self):
        self.wake()
        self.chat.snapshot.take = Mock()
        def stop(*args):
            self.chat.stopped.set()
            return 'look'
        self.brain.choose_source.side_effect = stop
        self.event('text', 'What do you see?')
        self.chat.snapshot.take.assert_not_called()
        self.brain.answer.assert_not_called()

    def test_no_camera_does_not_guess_or_disconnect(self):
        self.brain.vision = True
        self.brain.choose_source.return_value = 'look'
        self.chat.snapshot.take = Mock(return_value=None)
        self.answer('Hi Mochi, what do you see?', 'Unused')
        self.assertIn('camera', self.chat.history[-1]['content'])
        self.assertEqual(self.chat.history[-1]['source'], 'talk')
        self.assertEqual(self.chat.state, 'listening')
        self.brain.answer.assert_not_called()
        self.brain.vision = False
        self.answer('Look at this.', 'Unused')
        self.chat.snapshot.take.assert_called_once()
        self.assertIn('image model', self.chat.history[-1]['content'])

    def test_change_microphone_preserves_turn_and_history(self):
        self.wake()
        self.answer('My name is Ada.', 'Hi, Ada.')
        turn = self.chat.turn
        self.event('voice', True)
        self.chat.change_microphone('usb')
        self.chat.handle(self.chat.events.get_nowait(), self.pool)
        self.assertEqual(self.chat.mic, 'usb')
        self.assertFalse(self.chat.hearing)
        self.assertTrue(self.chat.capture_stop.is_set())
        self.assertFalse(self.chat.stopped.is_set())
        self.assertEqual(self.chat.turn, turn)
        self.assertEqual(self.chat.history[0]['content'], 'My name is Ada.')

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

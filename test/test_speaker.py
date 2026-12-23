import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import speaker


def silence():
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setparams((1, 2, 24000, 0, 'NONE', ''))
        wav.writeframes(bytes(1202))
    return buffer.getvalue()


class SpeakerTests(unittest.TestCase):
    @patch('speaker.shutil.which', return_value='/usr/bin/paplay')
    @patch('speaker.subprocess.check_output')
    def test_preferred_output_first(self, command, which):
        sinks = [dict(name=name, description=name) for name in ('usb', 'auto_null', 'internal')]
        command.side_effect = ['internal\n', json.dumps(sinks)]
        self.assertEqual([s['id'] for s in speaker.devices()], ['internal', 'usb'])

    @patch('speaker.subprocess.Popen')
    def test_drain_then_finish(self, popen):
        player = popen.return_value
        player.returncode = 0
        player.wait.side_effect = [subprocess.TimeoutExpired('paplay', .1), None, None]
        packets = []
        speaker.play(['First.', 'Second.'], lambda _: silence(),
                     lambda **e: packets.append(e), lambda: False, device='usb')
        self.assertIn('--device=usb', popen.call_args.args[0])
        self.assertEqual(packets, [
            dict(index=0, levels=[0., 0.], fps=40), dict(ended=0),
            dict(index=1, levels=[0., 0.], fps=40), dict(ended=1), dict(done=True)])
        self.assertEqual(player.wait.call_count, 3)

    @patch('speaker.subprocess.Popen')
    def test_disconnect_stops_playback_without_completion(self, popen):
        player = popen.return_value
        player.poll.return_value = None
        packets = []
        speaker.play(['Hello.'], lambda _: silence(), lambda **e: packets.append(e),
                     lambda: bool(packets))
        self.assertEqual(len(packets), 1)
        player.kill.assert_called_once()

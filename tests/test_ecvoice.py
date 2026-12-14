"""Offline EC200U USB protocol tests. No device, recording or filesystem I/O."""
from io import BytesIO
import os
import struct
import unittest
from unittest.mock import Mock, patch
import wave

from web import ecvoice as ec


_TOKEN = '10ab24cd'
_PATH = b'UFS:pv10ab24cd.wav'
_LIST = b'AT+QFLST="' + _PATH + b'"\r'
_GET = b'AT+QFDWL="' + _PATH + b'"\r'
_DESC = bytes([9, 4, 2, 0, 2, 255, 0, 0, 0,
               7, 5, 0x02, 2, 0, 2, 0, 7, 5, 0x84, 2, 0, 2, 0])


def _wav(rate=8000):
    buf = BytesIO()
    with wave.open(buf, 'wb') as out:
        out.setparams((1, 2, rate, 0, 'NONE', ''))
        # Control-like strings must be treated as PCM, even across USB transfers.
        out.writeframes(b'\r\nOK\r\n+QFDWL: 10,3938\r\n\x00\xff' * 72)
    return buf.getvalue()


def _reply(data, path=_PATH):
    size = str(len(data)).encode()
    return {
        _LIST: _LIST + b'\r\n+QFLST: "' + path + b'",' + size + b'\r\n\r\nOK\r\n',
        _GET: b'\r\nCONNECT\r\n' + data + b'\r\n+QFDWL: ' + size +
              b',' + b'%x' % ec._xor16(data) + b'\r\n\r\nOK\r\n',
    }


class LibusbPathTests(unittest.TestCase):
    def test_explicit_library_has_priority(self):
        with patch.dict(os.environ, PW_LIBUSB='/custom/libusb.dylib'), patch.object(ec.C, 'CDLL') as load:
            self.assertIs(ec._load_libusb(), load.return_value)
            load.assert_called_once_with('/custom/libusb.dylib')

    def test_relative_library_is_never_loaded(self):
        with patch.dict(os.environ, PW_LIBUSB='./libusb.dylib'), patch.object(ec.C, 'CDLL') as load:
            with self.assertRaisesRegex(ec.VoiceIOError, '绝对路径'):
                ec._load_libusb()
            load.assert_not_called()

    def test_fallback_to_brew_when_toolchain_missing(self):
        with patch.dict(os.environ, PW_LIBUSB=''), patch.object(ec.C, 'CDLL') as load:
            load.side_effect = [OSError(), OSError(), 'intel']
            self.assertEqual(ec._load_libusb(), 'intel')
            self.assertEqual([c.args[0] for c in load.call_args_list],
                             [str(ec._LIB), '/opt/homebrew/opt/libusb/lib/libusb-1.0.dylib',
                              '/usr/local/opt/libusb/lib/libusb-1.0.dylib'])

    def test_error_does_not_reveal_local_path_or_try_an_unrelated_library(self):
        with patch.dict(os.environ, PW_LIBUSB='/private/choice'), patch.object(ec.C, 'CDLL') as load:
            load.side_effect = OSError('/private/choice')
            with self.assertRaises(ec.VoiceIOError) as error:
                ec._load_libusb()
            self.assertNotIn('/private/', str(error.exception))
            load.assert_called_once()


class VoiceIOTests(unittest.TestCase):
    def setUp(self):
        # Exercise the real ctypes call/cleanup paths without loading any native library.
        self.lib = Mock()
        self.library = self.enterContext(patch.object(ec.C, 'CDLL', return_value=self.lib))
        self.lib.libusb_init.return_value = 0
        self.lib.libusb_open_device_with_vid_pid.return_value = 7
        self.lib.libusb_claim_interface.return_value = 0
        self.desc = _DESC
        self.sent = []
        self.pending = b''
        self.packets = 257
        self.responses = _reply(_wav())

        def configuration(_dev, active):
            active._obj.value = 1
            return 0

        def control(_dev, kind, req, *_args):
            self.assertEqual((kind, req), (0x80, 6))
            ec.C.memmove(_args[2], self.desc, len(self.desc))
            return len(self.desc)

        def bulk(_dev, ep, buf, length, n, timeout):
            self.assertTrue(0 < timeout <= 800)
            if ep == 2:
                cmd = buf.raw[:length]
                self.sent.append(cmd)
                self.pending += self.responses[cmd]
                n._obj.value = length
                return 0
            self.assertEqual(ep, 0x84)
            self.assertTrue(self.pending, 'unexpected additional USB read')
            count = min(length, self.packets, len(self.pending))
            ec.C.memmove(buf, self.pending, count)
            self.pending = self.pending[count:]
            n._obj.value = count
            return -7 if self.pending else 0  # partial packet on timeout

        self.lib.libusb_get_configuration.side_effect = configuration
        self.lib.libusb_control_transfer.side_effect = control
        self.lib.libusb_bulk_transfer.side_effect = bulk

    def test_only_read_commands_and_interface_2(self):
        self.assertEqual(ec.read_wave(_TOKEN), _wav())
        self.assertEqual(self.sent, [_LIST, _GET])
        self.lib.libusb_claim_interface.assert_called_once_with(7, 2)
        self.lib.libusb_release_interface.assert_called_once_with(7, 2)
        self.lib.libusb_close.assert_called_once_with(7)
        self.lib.libusb_exit.assert_called_once()
        self.assertEqual(ec._xor16(b'1234567890'), 0x3938)
        self.assertEqual(ec._xor16(b'abc'), 0x6162 ^ 0x6300)

    def test_fragmented_probes_require_pcm16_uplink(self):
        self.packets = 1
        query = b'AT+QAUDRD=?\r'
        self.responses = {b'AT\r': b'AT\r\r\nOK\r\n',
                          query: b'\r\n+QAUDRD: (0,1),<file_name>,(13),(0,1)\r\nOK\r\n'}
        self.assertTrue(ec.check_device())
        self.assertEqual(self.sent, [b'AT\r', query])
        self.responses[query] = self.responses[query].replace(b'(13)', b'(3)')
        self.assertFalse(ec.check_device())

    def test_unexpected_interface_never_writes(self):
        self.desc = _DESC.replace(b'\x84', b'\x83')
        with self.assertRaises(ec.VoiceIOError):
            ec.read_wave(_TOKEN)
        self.assertFalse(self.sent)
        self.lib.libusb_claim_interface.assert_not_called()
        self.lib.libusb_close.assert_called_once_with(7)

    def test_invalid_token_before_usb(self):
        for token in ('../a.wav', 'A1234567', '01234567\r', 'a'*9, 'abcd', None, 0):
            with self.assertRaises(ec.VoiceIOError):
                ec.read_wave(token)
        self.library.assert_not_called()

    def test_reject_ambiguous_or_out_of_bounds_size(self):
        for response in (b'+QFLST: "UFS:pv10ab24cdXwav",80', b'+QFLST: "SD:pv10ab24cd.wav",80',
                         b'+QFLST: "' + _PATH + b'",0', b'+QFLST: "' + _PATH + b'",99999999',
                         b'+QFLST: "' + _PATH + b'",80\r\n+QFLST: "other",100'):
            self.responses[_LIST] = response + b'\r\nOK\r\n'
            with self.assertRaises(ec.VoiceIOError):
                ec.read_wave(_TOKEN)
        self.assertNotIn(_GET, self.sent)

    def test_refuse_tampered_contents_size_or_end_code(self):
        raw = self.responses[_GET]
        for bad in (raw.replace(b'RIFF', b'RIxF'),
                    raw.replace(b'+QFDWL: %d,' % len(_wav()), b'+QFDWL: 40,'),
                    raw[:-4] + b'ERROR\r\n'):
            self.responses[_GET] = bad
            with self.assertRaises(ec.VoiceIOError):
                ec.read_wave(_TOKEN)

    def test_modem_error_is_redacted(self):
        self.responses[_LIST] = b'+CME ERROR: 405 PRIVATE\r\n'
        with self.assertRaises(ec.VoiceIOError) as exc:
            ec.read_wave(_TOKEN)
        self.assertNotIn('PRIVATE', str(exc.exception))
        self.assertNotIn(_TOKEN, str(exc.exception))
        self.assertEqual(self.sent, [_LIST])

    def test_deadline_releases_device(self):
        with patch.object(ec.time, 'monotonic', side_effect=[0, 0, 0, 8]):
            with self.assertRaisesRegex(ec.VoiceIOError, '超时'):
                ec.read_wave(_TOKEN)
        self.lib.libusb_release_interface.assert_called_once_with(7, 2)
        self.lib.libusb_close.assert_called_once_with(7)

    def test_extended_wav_with_placeholder_sizes(self):
        valid = _wav(16000)
        raw = (b'RIFF' + bytes(4) + b'WAVEJUNK' + struct.pack('<I', 1) + b'X\0fmt ' +
               struct.pack('<I', 18) + valid[20:36] + b'\0\0data' + b'\xff'*4 + valid[44:])
        self.responses = _reply(raw, _PATH[4:])
        self.assertEqual(ec.read_wave(_TOKEN), valid)

    def test_reject_invalid_pcm_even_if_checksum_matches(self):
        for bad in (_wav()[:75], _wav(22050), b'private' * 20):
            self.responses = _reply(bad)
            with self.assertRaises(ec.VoiceIOError):
                ec.read_wave(_TOKEN)

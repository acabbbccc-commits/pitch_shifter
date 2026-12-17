import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtGui import QWheelEvent
from main import Editor, audio, STYLE, sd

app = QApplication.instance() or QApplication([])
app.setStyle('Fusion')
app.setStyleSheet(STYLE)


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / '録音.01.wav'
        self.original = np.linspace(-.5, .5, 96000, dtype='f').reshape(-1, 2)
        sf.write(self.path, self.original, 48000, subtype='FLOAT')
        self.e = Editor()
        self.e.load(self.path, audio.read(self.path))
        self.w = self.e.w
        self.e.show()
        app.processEvents()

    def tearDown(self):
        self.e.edited = False
        self.e.close()
        self.e.deleteLater()
        app.processEvents()

    def test_drag_preview_delete_export(self):
        e, w = self.e, self.w
        a, b = w.width()//4, w.width()//2
        QTest.mousePress(w, Qt.LeftButton, pos=QPoint(a, 50))
        QTest.mouseMove(w, QPoint(b, 50))
        start, end = (round(48000*i/w.width()) for i in (a,b))
        self.assertEqual(w.stroke, (start, end))
        QTest.mouseMove(w, QPoint(a+5, 50))
        QTest.mouseRelease(w, Qt.LeftButton, pos=QPoint(a+5, 50))
        expected = np.concatenate((self.original[:start], self.original[end:]))
        np.testing.assert_array_equal(w.x, expected)
        self.assertEqual(w.marks, ())
        with patch('main.sd.OutputStream') as stream:
            e.home()
            QTest.keyClick(e, Qt.Key_Space)
            out = np.empty((len(expected)+1, 2), dtype='f')
            with self.assertRaises(sd.CallbackStop):
                stream.call_args.kwargs['callback'](out, len(out), self.timing(10), None)
            np.testing.assert_array_equal(out[:-1], expected)
            np.testing.assert_array_equal(out[-1], 0)
            stream.return_value.time = 10.1
            e.stop()
        for _ in range(4):  # stop, play, home, erase
            e.back.click()
        np.testing.assert_array_equal(w.x, self.original)
        e.forward.click()
        with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(self.root)), patch.object(
                QMessageBox, 'information') as info, patch.object(QMessageBox, 'warning') as warning:
            for n in range(2):
                e.split.click()
                for _ in range(500):
                    if not e.task:
                        break
                    QTest.qWait(10)
                warning.assert_not_called()
                self.assertEqual(info.call_count, n+1)
        files = sorted((self.root/'録音.01_parts').glob('*.wav'))
        self.assertEqual(len(files), 1)
        np.testing.assert_allclose(audio.read(files[0])[0], expected, atol=2e-7)
        np.testing.assert_array_equal(audio.read(self.path)[0], self.original)
        self.assertTrue((self.root/'録音.01_parts_2').is_dir())

    @staticmethod
    def timing(when):
        return SimpleNamespace(outputBufferDacTime=when, currentTime=when-.2)

    @patch('main.sd.OutputStream')
    def test_playhead_tracks_output_and_pause(self, stream):
        e, w = self.e, self.w
        w.pos = w.a = 12000
        w.b = 24000
        e.zoom(2)
        e.play()
        device = stream.return_value
        write = stream.call_args.kwargs['callback']
        out = np.empty((4800, 2), dtype='f')
        write(out, len(out), self.timing(10), None)
        np.testing.assert_array_equal(out, self.original[12000:16800])
        write(out, len(out), self.timing(10.15), None)
        for now, pos in [(9.95, 12000), (10.05, 14400), (10.12, 16800), (10.16, 17280)]:
            device.time = now
            e.tick()
            self.assertEqual(w.pos, pos)
        device.time = 10.2
        e.pause()
        self.assertEqual(w.pos, 19200)
        self.assertEqual(e.counter.text(), '00:00.400')
        device.abort.assert_called_once()
        device.close.assert_called_once()
        e.play()
        with self.assertRaises(sd.CallbackStop):
            stream.call_args.kwargs['callback'](out, len(out), self.timing(11), None)
        np.testing.assert_array_equal(out, self.original[19200:24000])
        device.time = 11.12
        e.tick()
        self.assertEqual(w.pos, 24000)
        device.active = False
        e.tick()
        self.assertEqual(w.pos, w.a)
        self.assertFalse(e.timer.isActive())

    def test_click_cancel_reverse(self):
        e, w = self.e, self.w
        a, b = QPoint(40, 60), QPoint(160, 90)
        QTest.mouseClick(w, Qt.LeftButton, pos=b)
        self.assertEqual(w.pos, round(48000*160/w.width()))
        count = len(e.undo)
        QTest.mousePress(w, Qt.LeftButton, pos=b)
        QTest.mouseMove(w, a)
        QTest.keyClick(e, Qt.Key_Escape)
        QTest.mouseRelease(w, Qt.LeftButton, pos=a)
        self.assertEqual(len(e.undo), count)
        e.zoom(2)
        e.pan(3000)
        QTest.mousePress(w, Qt.LeftButton, pos=b)
        QTest.mouseRelease(w, Qt.LeftButton, pos=a)
        i,j = (3000+round(24000*v/w.width()) for v in (40,160))
        np.testing.assert_array_equal(w.x, np.concatenate((self.original[:i],self.original[j:])))
        e.back.click()
        self.assertEqual((w.left, w.span, w.pos), (3000, 24000, round(48000*160/w.width())))

    def test_history_shortcuts(self):
        e, w = self.e, self.w
        states = [e.state()]
        for action in (lambda: QTest.mouseClick(w, Qt.LeftButton, pos=QPoint(150, 50)),
                       e.mark, lambda: e.choose_part(1), e.clear_selection,
                       lambda: e.zoom(2), lambda: e.scroll.setValue(2000),
                       e.home, e.unmark, lambda: e.fmt.setCurrentIndex(2),
                       lambda: e.load(self.root/'other.wav', (self.original[:5000], 44100))):
            action()
            states.append(e.state())
        for expected in reversed(states[:-1]):
            QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier)
            self.assertEqual(e.state(), expected)
        QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier)
        self.assertIsNone(w.x)
        self.assertFalse(e.back.isEnabled())
        self.assertEqual(e.part.count(), 0)
        for expected in states:
            QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
            self.assertEqual(e.state(), expected)
            self.assertEqual(e.fmt.currentIndex(), expected.fmt)
        self.assertFalse(e.forward.isEnabled())
        e.back.click()
        e.home()
        self.assertTrue(e.forward.isEnabled())
        e.zoom(2)
        self.assertFalse(e.forward.isEnabled())

    def test_grouped_scroll_and_cancel_drag(self):
        e, w = self.e, self.w
        e.zoom(2)
        before = e.state()
        e.scroll.setSliderDown(True)
        for left in (100, 300, 1500):
            e.scroll.setValue(left)
        e.scroll.setSliderDown(False)
        e.back.click()
        self.assertEqual(e.state(), before)
        QTest.mousePress(w, Qt.LeftButton, pos=QPoint(120, 50))
        QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier)
        QTest.mouseRelease(w, Qt.LeftButton, pos=QPoint(180, 50))
        self.assertEqual(e.state(), before)
        e.forward.click()
        self.assertEqual(w.left, 1500)

    @patch('main.sd.OutputStream')
    def test_play_history(self, stream):
        e = self.e
        stream.return_value.time = 10
        before = e.state()
        e.listen_part()
        playing = e.state()
        e.play()
        self.assertIsNone(e.playback)
        e.back.click()
        self.assertEqual(e.state(), playing)
        e.back.click()
        self.assertEqual(e.state(), before)
        e.forward.click()
        self.assertEqual(e.state(), playing)
        e.forward.click()
        self.assertIsNone(e.playback)

    def test_boundaries(self):
        e, w = self.e, self.w
        for w.pos in (5000, 10000, 20000, 30000, 40000):
            e.mark()
        for w.a, w.b, expected in [(10000, 30000, (5000,20000)),
                                   (0, 5000, (15000,)), (15000,23000,())]:
            e.erase(w.a, w.b)
            self.assertEqual(w.marks, expected)
        e.unmark()
        self.assertEqual(w.marks, ())
        w.a, w.b = 0, len(w.x)
        e.erase(w.a, w.b)
        self.assertEqual(len(w.x), 15000)

    def test_formats(self):
        for fmt in ('wav','flac','mp3'):
            folder = audio.export(self.root/f'out_{fmt}.{fmt}', self.original, 48000, (24000,))
            files = list(folder.glob('*.'+fmt))
            self.assertEqual(len(files), 2)
            for f in files:
                self.assertEqual(sf.info(f).channels, 2)
                self.assertEqual(sf.info(f).frames, 24000)

    def test_resample_with_ffmpeg(self):
        path = self.root / '変換 テスト.wav'
        sf.write(path, self.original[:2400, 0], 24000)
        samples, rate = audio.read(path)
        self.assertEqual(rate, 48000)
        self.assertEqual(samples.shape, (4800, 2))
        self.assertGreater(np.max(np.abs(samples)), .1)

    def test_mac_bundled_ffmpeg(self):
        with patch.object(audio, '__file__', str(self.root / 'audio_engine.py')), \
                patch('audio_engine.sys.platform', 'darwin'), \
                patch('audio_engine.subprocess.run') as run:
            (self.root / 'ffmpeg').touch()
            run.return_value = SimpleNamespace(returncode=0, stdout=b'')
            audio.ffmpeg(['-i', 'test.wav'])
            self.assertEqual(run.call_args.args[0][0], str(self.root / 'ffmpeg'))
            self.assertEqual(run.call_args.kwargs['creationflags'], 0)

    def test_trackpad_zoom(self):
        def wheel(y, phase=Qt.ScrollUpdate):
            event = QWheelEvent(QPointF(), QPointF(), QPoint(), QPoint(0, y),
                                Qt.NoButton, Qt.NoModifier, phase, False)
            self.w.wheelEvent(event)

        wheel(0, Qt.ScrollBegin)
        wheel(60)
        self.assertEqual(self.w.span, 48000)
        wheel(60)
        wheel(0, Qt.ScrollEnd)
        self.assertEqual(self.w.span, 24000)
        wheel(-120)
        self.assertEqual(self.w.span, 48000)


if __name__ == '__main__':
    unittest.main()

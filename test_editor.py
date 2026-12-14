import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import soundfile as sf
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint
from main import Editor, audio, DEFAULT

app = QApplication.instance() or QApplication([])


class Tests(unittest.TestCase):
    def setUp(self):
        self.e = Editor()
        self.e.demo()
        self.w = self.e.w

    def wait(self):
        for _ in range(1000):
            app.processEvents()
            if not self.e.task:
                return
            QTest.qWait(10)
        self.fail('timeout')

    def test_edit(self):
        e, w = self.e, self.w
        original = w.x
        w.resize(800, 200)
        QTest.mousePress(w, Qt.LeftButton, pos=QPoint(100, 50))
        QTest.mouseMove(w, QPoint(300, 50))
        QTest.mouseRelease(w, Qt.LeftButton, pos=QPoint(300, 50))
        self.assertEqual((w.a,w.b), (48000,144000))
        e.mark()
        e.cut.click()
        self.assertEqual(len(w.x), 6*w.rate)
        e.paste.click()
        np.testing.assert_array_equal(w.x,original)
        e.back.click()
        e.back.click()
        self.assertEqual(w.marks,(48000,))
        e.keep.click()
        self.assertEqual(len(w.x),2*w.rate)
        e.back.click()
        e.delete.click()
        e.back.click()
        e.forward.click()
        self.assertEqual(len(w.x),6*w.rate)

    def test_export(self):
        e, w = self.e, self.w
        e.preset('宇宙通信')
        for t in [1, 5]:
            w.pos = w.rate*t
            e.mark()
        with tempfile.TemporaryDirectory() as folder, patch.object(QFileDialog,'getExistingDirectory',return_value=folder), patch.object(QMessageBox,'information'), patch.object(QMessageBox,'warning') as warn:
            e.split.click()
            self.wait()
            warn.assert_not_called()
            paths = sorted(Path(folder).glob('*/*.wav'))
            self.assertEqual([sf.info(p).frames for p in paths], [48000,192000,144000])
            merged = np.concatenate([sf.read(p)[0] for p in paths])
            np.testing.assert_allclose(merged,e.cached[:,0],atol=2e-7)
            for ext in ['flac','mp3','wav']:
                p = Path(folder)/('テスト.'+ext)
                audio.save(p, np.repeat(w.x,2,axis=1), w.rate)
                self.assertEqual(audio.read(p)[0].shape, (len(w.x),2))
                with self.assertRaises(FileExistsError):
                    audio.save(p, w.x, w.rate)

    def test_fx(self):
        x,r = self.w.x,self.w.rate
        for i in [0,1,2,3,5,6]:
            cfg=list(DEFAULT)
            cfg[i]=4
            y=audio.render(x,r,cfg)
            self.assertEqual(y.shape,x.shape)
            self.assertFalse(np.allclose(x,y))
        t=np.arange(2*r)/r
        x=(.3*np.sin(2*np.pi*440*t)).astype('f')[:,None]
        for p,f,expected in [(12,0,880),(0,4,440)]:
            y=audio.shift(x,r,p,f)
            peak=np.argmax(abs(np.fft.rfft(y[r//2:3*r//2,0])))
            self.assertAlmostEqual(peak,expected,delta=3)

    def test_feminine_voice(self):
        e = self.e
        for rate, channels in [(44100, 2), (48000, 1)]:
            t = np.arange(rate*2)/rate
            tone = .25*np.sin(2*np.pi*160*t) + .05*np.sin(2*np.pi*3200*t)
            x = np.repeat(tone.astype('f')[:, None], channels, axis=1)
            e.load(Path('voice.wav'), (x, rate))
            for mode, steps in [('高さを維持', 0), ('ナチュラル', 4), ('明るめ', 6)]:
                e.preset(f'女声（{mode}）')
                result = []
                e.processed(result.append)
                self.wait()
                y, = result
                self.assertEqual(x.shape, y.shape)
                self.assertLessEqual(np.max(np.abs(y)), 1)
                spectrum = abs(np.fft.rfft(y[rate//2:3*rate//2, 0]))
                self.assertAlmostEqual(np.argmax(spectrum), 160*2**(steps/12), delta=3)
                if not steps:
                    self.assertFalse(np.allclose(x, y))
                    # Cancel the +3 st envelope shift to isolate the tone controls.
                    eq = audio.feminine_voice(x, rate, 0, -3, 75)
                    bands = abs(np.fft.rfft(eq[rate//2:3*rate//2, 0]))
                    self.assertGreater(bands[3200]/bands[160], .25)
            e.bypass.setChecked(True)
            e.processed(result.append)
            self.assertIs(result[-1], x)
            e.preset()
            self.assertEqual(tuple(s.value() for s in e.sliders), DEFAULT)

    def test_voice_resonance(self):
        rate = 48000
        t = np.arange(rate)/rate
        # A synthetic vowel with a resonance at 960 Hz and 120 Hz harmonics.
        x = sum((.005+.04*np.exp(-.5*((f-960)/200)**2))*np.sin(2*np.pi*f*t)
                for f in range(120, 5400, 120)).astype('f')[:, None]
        y = audio.feminine_voice(x, rate, 0, 0, 75)
        peak = np.argmax(abs(np.fft.rfft(y[:, 0])))
        self.assertIn(peak, (1080, 1200))
        silence = np.zeros((15, 2), dtype='f')
        np.testing.assert_array_equal(audio.feminine_voice(silence, rate, 0, 0, 100), silence)

    def test_play_silence(self):
        self.e.start_audio(np.zeros_like(self.w.x))
        QTest.qWait(150)
        self.e.pause()
        self.assertGreater(self.w.pos,0)


if __name__=='__main__':
    unittest.main()

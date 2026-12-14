import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
from main import Editor, audio, DEFAULT

app = QApplication.instance() or QApplication([])


class Parts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'presets.json'
        self.e = e = Editor(self.path)
        e.demo()
        for sec in (2,5):
            e.w.pos = sec*e.w.rate
            e.mark()
        e.choose_part(1)

    def test_effects(self):
        e = self.e
        e.sliders[6].setValue(-12)
        w = e.w
        y = audio.render_parts(w.x,w.rate,w.marks,e.effects)
        a,b = w.marks
        np.testing.assert_array_equal(y[:a],w.x[:a])
        np.testing.assert_allclose(y[a:b],w.x[a:b]*10**(-12/20))
        np.testing.assert_array_equal(y[b:],w.x[b:])
        e.choose_part(0)
        self.assertEqual(e.sliders[6].value(),0)
        e.choose_part(1)
        self.assertEqual(e.sliders[6].value(),-12)
        effects=e.effects
        e.copy_all()
        self.assertEqual(len(set(e.effects)),1)
        e.history(False)
        self.assertEqual(e.effects,effects)
        e.edit('cut')
        e.edit('paste')
        self.assertEqual(e.effects,effects)
        self.assertEqual(w.marks,(a,b))
        e.unmark()
        self.assertEqual(len(e.effects),2)
        e.history(False)
        self.assertEqual(e.effects,effects)

    def test_save(self):
        e=self.e
        e.sliders[0].setValue(36)
        e.sliders[-1].setValue(30)
        with patch.object(QInputDialog,'getText',return_value=('声 A',True)):
            e.save_preset()
        other=Editor(self.path)
        other.demo()
        other.preset('声 A')
        self.assertEqual(other.effects[0],e.effects[1])
        self.assertEqual(e.effects[0],(DEFAULT,False))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            other.delete_preset()
        self.assertNotIn('声 A',Editor(self.path).bank)

    def test_high(self):
        r=48000
        x=(.3*np.sin(2*np.pi*440*np.arange(2*r)/r)).astype('f')[:,None]
        for pitch in (24,36):
            cfg=list(DEFAULT)
            cfg[0]=pitch
            y=audio.render(x,r,cfg)
            self.assertEqual(y.shape,x.shape)
            peak=np.argmax(abs(np.fft.rfft(y[r//2:3*r//2,0])))
            self.assertAlmostEqual(peak,440*2**(pitch/12),delta=5)


if __name__=='__main__':
    unittest.main()

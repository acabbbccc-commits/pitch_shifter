import sys
from bisect import bisect_right
from collections import deque
from functools import wraps
from typing import NamedTuple
from pathlib import Path
import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QThread, QTimer, QSignalBlocker
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QLabel, QPushButton, QScrollBar, QFileDialog, QMessageBox,
    QComboBox, QFrame)
import audio_engine as audio
from timeline import Wave, clock, UI_FONT, BRAND_FONT, MONO_FONT


STYLE = """
QWidget { background:#11161e; color:#e6edf5; font: 10pt "%s"; }
QFrame#panel { background:#19212c; border:1px solid #2b3645; border-radius:12px; }
QLabel { background:transparent; }
QLabel#quiet { color:#9baec3; }
QLabel#brand { color:#59ddc4; font:bold 19pt "%s"; }
QLabel#title { font:bold 12pt "%s"; }
QLabel#digits { font: bold 15pt "%s"; color:#69e4cc; }
QPushButton, QComboBox { border:1px solid #394656; background:#242f3d; padding:6px 12px; border-radius:6px; }
QPushButton:hover, QComboBox:hover { background:#35475a; }
QPushButton:pressed { background:#435f76; }
QPushButton#primary { color:#09201e; background:#59ddc4; font-weight:bold; border-color:#59ddc4; }
QPushButton#primary:hover { background:#88f6da; }
QLabel#eraser { color:#ff9c9c; font-weight:bold; }
QPushButton#mark:enabled { color:#ffbd80; }
QPushButton:disabled, QPushButton#primary:disabled { background:#202733; color:#68778a; border-color:#2e3845; }
QScrollBar:horizontal {height:11px; background:#11161e;}
QScrollBar::handle:horizontal {background:#44576d; border-radius:4px; min-width:22px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QToolTip {background:#263445; color:white;}
""" % (UI_FONT, BRAND_FONT, UI_FONT, MONO_FONT)


def label(text, style=''):
    item = QLabel(text)
    item.setObjectName(style)
    return item


def button(text, fn, style='', tip=''):
    b = QPushButton(text)
    b.setFocusPolicy(Qt.NoFocus)
    b.setObjectName(style)
    b.clicked.connect(lambda: fn())
    b.setToolTip(tip)
    return b


def row(parent, *items):
    line = QHBoxLayout()
    line.setSpacing(8)
    for item in items:
        if item is None:
            line.addStretch()
        else:
            line.addWidget(item)
    parent.addLayout(line)
    return line


def panel(parent, stretch=0):
    frame = QFrame()
    frame.setObjectName('panel')
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 12, 16, 12)
    layout.setSpacing(9)
    parent.addWidget(frame, stretch)
    return layout


class Task(QThread):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.error = None

    def run(self):
        try:
            self.result = self.fn()
        except Exception as e:
            self.error = str(e) or type(e).__name__


class Playback:
    def __init__(self, samples, rate):
        self.samples = samples
        self.rate = rate
        self.written = self.position = 0
        self.pending = deque()
        self.stream = sd.OutputStream(samplerate=rate, channels=samples.shape[1],
                                      dtype='float32', callback=self.write)

    def write(self, out, frames, timing, status):
        start = self.written
        n = min(frames, len(self.samples)-start)
        out[:n] = self.samples[start:start+n]
        out[n:] = 0
        # The callback fills buffers ahead of the audible playhead.
        when = timing.outputBufferDacTime
        if when <= 0:
            when = timing.currentTime + self.stream.latency
        self.pending.append((when, start, n))
        self.written += n
        if self.written == len(self.samples):
            raise sd.CallbackStop

    def audible_frame(self):
        now = self.stream.time
        while self.pending:
            when, start, n = self.pending[0]
            if now < when:
                break
            offset = round((now-when)*self.rate)
            self.position = start + min(n, offset)
            if offset < n:
                break
            self.pending.popleft()
        return self.position

    def close(self):
        try:
            self.stream.abort()
        finally:
            self.stream.close()


class State(NamedTuple):
    path: Path | None
    samples: np.ndarray | None
    rate: int
    marks: tuple
    pos: int
    a: int
    b: int
    left: int
    span: int
    fmt: int
    playing: bool
    edited: bool


def undoable(action):
    @wraps(action)
    def wrapped(self, *args, **kwargs):
        if self.recording:
            return action(self, *args, **kwargs)
        before = self.state()
        self.recording = True
        try:
            result = action(self, *args, **kwargs)
        finally:
            self.recording = False
        self.record(before)
        return result
    return wrapped


class Editor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.part_key = None
        self.setWindowTitle('ToneCut  |  波形消しゴム')
        self.resize(1060, 640)
        self.setAcceptDrops(True)
        self.task = self.playback = None
        self.undo, self.redo = [], []
        self.path = self.drag_start = self.scroll_start = None
        self.edited = self.recording = False
        self.format_index = 0
        self.body = QWidget()
        self.setCentralWidget(self.body)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(20, 14, 20, 12)
        layout.setSpacing(12)
        self.file = label('ファイル未選択', 'quiet')
        self.file.setMinimumWidth(90)
        self.split = button('分割出力', self.output, 'primary')
        self.fmt = QComboBox()
        self.fmt.addItems(['WAV', 'FLAC', 'MP3'])
        self.fmt.currentIndexChanged.connect(self.change_format)
        row(layout, label('ToneCut', 'brand'), button('＋  音声を開く', self.choose),
            self.file, None, label('出力形式', 'quiet'), self.fmt, self.split)

        track = panel(layout, 1)
        self.playbtn = button('▶  再生', self.play, 'primary', 'Space')
        self.playbtn.setMinimumWidth(100)
        self.counter = label('00:00.000', 'digits')
        self.length = label('/  00:00.000', 'quiet')
        self.parts = label('分割点  0', 'quiet')
        row(track, button('先頭', self.home), self.playbtn, button('■  停止', self.stop),
            self.counter, self.length, None, self.parts, button('－', lambda: self.zoom(.5)),
            button('＋', lambda: self.zoom(2)), button('全体', lambda: self.zoom(.00001)))
        self.w = Wave()
        self.w.changed.connect(self.update_ui)
        self.w.seek.connect(self.begin_drag)
        self.w.released.connect(self.end_drag)
        self.w.zoomed.connect(self.zoom)
        track.addWidget(self.w, 1)
        self.scroll = QScrollBar(Qt.Horizontal)
        self.scroll.sliderPressed.connect(self.begin_scroll)
        self.scroll.sliderReleased.connect(self.end_scroll)
        self.scroll.valueChanged.connect(self.scroll_to)
        track.addWidget(self.scroll)
        self.duration = label('', 'eraser')
        row(track, label('消しゴム', 'eraser'), label('左右になぞって削除  ·  離すと前後をつなぎます'),
            self.duration, None, label('クリックで再生位置を移動', 'quiet'))
        # Qt maps portable Ctrl shortcuts to Command on macOS.
        undo_key = QKeySequence('Ctrl+Z')
        redo_key = QKeySequence('Ctrl+Shift+Z')
        undo_tip = undo_key.toString(QKeySequence.NativeText)
        redo_tip = redo_key.toString(QKeySequence.NativeText)
        self.back = button('元に戻す', lambda: self.history(False), '', undo_tip)
        self.forward = button('やり直す', lambda: self.history(True), '', redo_tip)
        self.add = button('分割点を追加', self.mark, 'mark', '再生位置で分割  [S]')
        self.remove = button('分割点を解除', self.unmark, '', '再生位置に最も近い分割点を解除')
        row(track, self.back, self.forward, None, self.add, self.remove)

        parts = panel(layout)
        self.part = QComboBox()
        self.part.setMinimumWidth(285)
        self.part.activated.connect(self.choose_part)
        self.listen = button('区間を試聴', self.listen_part)
        row(parts, label('出力区間', 'title'), self.part, self.listen, None,
            label('分割点を追加した場合のみ、複数ファイルに保存します。', 'quiet'))
        self.status = label('音声を開くか、波形エリアにファイルをドロップしてください。', 'quiet')
        row(layout, self.status, None, label(f'Space  再生 / 一時停止    {undo_tip}  元に戻す    {redo_tip}  やり直す    S  分割', 'quiet'))
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        for key, action in [('Space', self.play), ('Ctrl+O', self.choose), (undo_key, self.back.click),
                            (redo_key, self.forward.click), ('Ctrl+Y', self.forward.click),
                            ('S', self.mark), ('Esc', self.clear_selection)]:
            QShortcut(key, self.body, activated=lambda fn=action: self.shortcut(fn))
        self.update_ui()

    def shortcut(self, fn):
        if self.task or self.scroll_start is not None:
            return
        if self.w.stroke is None:
            fn()
        elif fn in (self.clear_selection, self.back.click):
            self.cancel_drag()

    def update_ui(self):
        w = self.w
        ready = w.x is not None
        self.sync_part()
        for item in (self.playbtn, self.add):
            item.setEnabled(ready)
        self.split.setEnabled(ready)
        self.remove.setEnabled(bool(w.marks))
        self.back.setEnabled(bool(self.undo))
        self.forward.setEnabled(bool(self.redo))
        self.parts.setText(f'分割点  {len(w.marks)}')
        self.split.setText(f'分割出力  ({len(w.marks)+1} 件)' if w.marks else '音声を書き出す')
        if not ready:
            self.counter.setText(clock(0))
            self.length.setText('/  '+clock(0))
            self.duration.clear()
            with QSignalBlocker(self.scroll):
                self.scroll.setRange(0, 0)
        else:
            self.counter.setText(clock(w.pos/w.rate))
            self.length.setText('/  '+clock(len(w.x)/w.rate))
            a, b = w.stroke or (0, 0)
            self.duration.setText(f'削除予定  {(b-a)/w.rate:.3f} 秒  (Esc で取消)' if b>a else '')
            with QSignalBlocker(self.scroll):
                self.scroll.setRange(0, len(w.x)-w.span)
                self.scroll.setPageStep(w.span)
                self.scroll.setSingleStep(max(1, w.span//10))
                self.scroll.setValue(w.left)

    @undoable
    def change_format(self, index):
        self.format_index = index

    def begin_scroll(self):
        self.scroll_start = self.state()

    def end_scroll(self):
        before, self.scroll_start = self.scroll_start, None
        self.record(before)

    def scroll_to(self, left):
        before = self.state()
        self.pan(left)
        if self.scroll_start is None:
            self.record(before)

    def pan(self, left):
        self.w.left = left
        self.w.refresh()

    @undoable
    def zoom(self, factor):
        w = self.w
        if w.x is None:
            return
        anchor = w.pos if w.left <= w.pos <= w.left+w.span else w.left+w.span//2
        w.span = min(len(w.x), max(480, int(w.span/factor)))
        self.pan(max(0, min(anchor-w.span//2, len(w.x)-w.span)))

    @undoable
    def clear_selection(self):
        self.pause()
        self.w.stroke = None
        self.w.a = self.w.b = self.w.pos
        self.update_ui()
        self.w.update()

    @undoable
    def home(self):
        if self.w.x is not None:
            self.pause()
            self.w.pos = 0
            self.clear_selection()
            self.pan(0)

    def run(self, message, fn, done):
        self.pause()
        self.status.setText(message)
        self.body.setEnabled(False)
        self.task = Task(fn)
        self.done = done
        self.task.finished.connect(self.finish)
        self.task.start()

    def finish(self):
        task, self.task = self.task, None
        self.body.setEnabled(True)
        self.status.setText('波形をなぞって削除できます。ホイールで拡大・縮小できます。')
        if task.error:
            QMessageBox.warning(self, '処理できませんでした', task.error)
        else:
            self.done(task.result)
        task.deleteLater()

    def replace_ok(self):
        return not self.edited or QMessageBox.question(self, '音声の切り替え',
            '現在の編集内容を保存せずに別の音声を開きますか？') == QMessageBox.Yes

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, '音声を開く', '',
            '音声 (*.wav *.mp3 *.flac *.ogg *.m4a *.aac *.opus *.aiff *.wma *.mp4);;すべて (*.*)')
        if path:
            self.open_file(Path(path))

    def open_file(self, path):
        if self.replace_ok():
            before = self.state()
            self.run('読み込み中…', lambda: audio.read(path), lambda data: self.load(path, data, before))

    def load(self, path, data, before=None):
        if before is None:
            before = self.state()
        self.pause()
        self.edited = False
        x, rate = data
        self.set_file(path, rate)
        self.w.load(x, rate, (), 0)
        self.record(before)
        self.status.setText('波形をなぞって削除できます。ホイールで拡大・縮小できます。')

    def set_file(self, path, rate):
        self.path = path
        if path is None:
            self.file.setText('ファイル未選択')
            self.file.setToolTip('')
            return
        self.file.setTextFormat(Qt.PlainText)
        self.file.setText((path.name if len(path.name)<24 else path.stem[:18]+'…')+f'  ·  {rate/1000:g} kHz')
        self.file.setToolTip(str(path))

    def dragEnterEvent(self, e):
        if not self.task and e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if not self.task:
            self.open_file(Path(e.mimeData().urls()[0].toLocalFile()))

    def state(self):
        w = self.w
        return State(self.path, w.x, w.rate, w.marks, w.pos, w.a, w.b, w.left, w.span,
                     self.format_index, self.playback is not None, self.edited)

    def record(self, before):
        # Audio arrays are shared until an edit replaces them.
        if before.samples is self.w.x and before == self.state():
            return
        self.undo.append(before)
        self.redo.clear()
        while len(self.undo)>1 and (len(self.undo)>60 or sum(
                {id(s.samples):s.samples.nbytes for s in self.undo
                 if s.samples is not None and s.samples is not self.w.x}.values())>512*1024**2):
            self.undo.pop(0)
        self.update_ui()

    def history(self, forward):
        src, dst = (self.redo, self.undo) if forward else (self.undo, self.redo)
        if src:
            dst.append(self.state())
            self.restore(src.pop())
            self.status.setText('やり直しました。' if forward else '元に戻しました。')

    def restore(self, state):
        self.pause()
        self.set_file(state.path, state.rate)
        self.edited = state.edited
        self.format_index = state.fmt
        with QSignalBlocker(self.fmt):
            self.fmt.setCurrentIndex(state.fmt)
        w = self.w
        w.stroke = None
        w.x, w.rate, w.marks = state.samples, state.rate, state.marks
        w.pos, w.a, w.b = state.pos, state.a, state.b
        w.left, w.span = state.left, state.span
        w.refresh()
        if state.playing:
            self.start_audio()

    def begin_drag(self):
        self.drag_start = self.state()
        self.pause()

    def cancel_drag(self):
        before, self.drag_start = self.drag_start, None
        self.restore(before)

    def end_drag(self, a, b):
        before, self.drag_start = self.drag_start, None
        if a < b:
            self.erase(a, b, before)
        else:
            self.record(before)

    def erase(self, a, b, before=None):
        w = self.w
        if w.x is not None and b-a == len(w.x):
            if before is not None:
                self.restore(before)
            self.status.setText('音声全体は削除できません。残す部分を含めずになぞってください。')
            return
        if w.x is None or not 0 < b-a < len(w.x):
            return
        if before is None:
            before = self.state()
        self.pause()
        self.edited = True
        x = np.concatenate((w.x[:a], w.x[b:]))
        marks = tuple(m for m in w.marks if m < a)
        marks += tuple(m-(b-a) for m in w.marks if m > b)
        span = min(w.span, len(x))
        left = max(0, min(w.left, len(x)-span))
        w.load(x, w.rate, marks, a)
        w.span = span
        self.pan(left)
        self.record(before)
        self.status.setText(f'{(b-a)/w.rate:.3f} 秒を削除しました。{self.back.toolTip()} で元に戻せます。')

    @undoable
    def mark(self):
        w = self.w
        if w.x is None:
            return
        self.pause()
        if not 0<w.pos<len(w.x) or w.pos in w.marks:
            self.status.setText('先頭・末尾・既存の分割点以外の位置をクリックしてください。')
            return
        self.edited = True
        w.marks = tuple(sorted((*w.marks, w.pos)))
        self.status.setText(f'{clock(w.pos/w.rate)} に分割点を追加しました。')
        self.update_ui()
        w.update()

    @undoable
    def unmark(self):
        w = self.w
        if w.marks:
            self.pause()
            self.edited = True
            near = min(w.marks, key=lambda m: abs(m-w.pos))
            w.marks = tuple(m for m in w.marks if m!=near)
            self.status.setText('分割点を解除しました。')
            self.update_ui()
            w.update()

    def index(self):
        return bisect_right(self.w.marks, self.w.pos)

    def sync_part(self):
        w = self.w
        ready = w.x is not None
        for widget in (self.part, self.listen):
            widget.setEnabled(ready)
        key = (w.marks, len(w.x), w.rate) if ready else None
        if key != self.part_key:
            self.part_key = key
            self.part.clear()
            if not ready:
                w.active = (0, 0)
                return
            for i, (a, b) in enumerate(zip((0, *w.marks), (*w.marks, len(w.x))), 1):
                self.part.addItem(f'区間 {i:02}    {clock(a/w.rate)}  –  {clock(b/w.rate)}')
        i = self.index()
        if ready:
            self.part.setCurrentIndex(i)
            w.active = (w.marks[i-1] if i else 0, w.marks[i] if i<len(w.marks) else len(w.x))

    @undoable
    def choose_part(self, i):
        if i < 0:
            return
        self.pause()
        w = self.w
        w.pos = w.a = (0, *w.marks)[i]
        w.b = (*w.marks, len(w.x))[i]
        self.pan(min(w.a, len(w.x)-w.span))

    @undoable
    def listen_part(self):
        self.choose_part(self.index())
        self.play()

    def pause(self):
        if self.playback is not None:
            self.timer.stop()
            self.w.pos = self.origin + self.playback.audible_frame()
            self.playback.close()
            self.playback = None
            self.playbtn.setText('▶  再生')
            self.show_position()

    @undoable
    def stop(self):
        self.reset_playhead()

    def reset_playhead(self):
        self.pause()
        self.w.pos = self.w.a
        if self.w.x is not None and not self.w.left <= self.w.pos <= self.w.left+self.w.span:
            self.pan(min(self.w.pos, len(self.w.x)-self.w.span))
        self.update_ui()
        self.w.update()

    @undoable
    def play(self):
        if self.playback is not None:
            self.pause()
        elif self.w.x is not None:
            self.start_audio()

    def start_audio(self):
        w = self.w
        self.end = w.b if w.a<w.b else len(w.x)
        if w.pos>=self.end or w.pos<w.a:
            w.pos = w.a if w.a<self.end else 0
        self.origin = w.pos
        try:
            self.playback = Playback(w.x[w.pos:self.end], w.rate)
            self.playback.stream.start()
        except Exception as exc:
            if self.playback is not None:
                self.playback.close()
                self.playback = None
            QMessageBox.warning(self, '再生デバイスを確認してください', str(exc))
            return
        self.show_position()
        self.playbtn.setText('Ⅱ  一時停止')
        self.timer.start(16)

    def tick(self):
        if self.playback is None:
            return
        if not self.playback.stream.active:
            self.reset_playhead()
            return
        self.w.pos = self.origin + self.playback.audible_frame()
        self.show_position()

    def show_position(self):
        w = self.w
        if not w.left<=w.pos<=w.left+w.span:
            self.pan(min(w.pos, len(w.x)-w.span))
        self.counter.setText(clock(w.pos/w.rate))
        if self.part.currentIndex() != self.index():
            self.sync_part()
        w.update()

    def output(self):
        self.pause()
        parent = QFileDialog.getExistingDirectory(self, '保存先を選択（専用フォルダーを作成）',
                                                  str(self.path.absolute().parent))
        if not parent:
            return
        base = Path(parent) / (self.path.stem + '_parts')
        folder = base
        i = 1
        while folder.exists():
            i += 1
            folder = base.with_name(f'{base.name}_{i}')
        path = Path(str(folder) + '.' + self.fmt.currentText().lower())
        x, rate, marks = self.w.x, self.w.rate, self.w.marks
        self.run('書き出し中…', lambda: audio.export(path, x, rate, marks),
                 lambda result: QMessageBox.information(self, '書き出し完了',
                     f'{len(marks)+1} ファイルを保存しました。\n{result}'))

    def closeEvent(self, e):
        if self.task:
            e.ignore()
            return
        self.pause()
        if self.edited and QMessageBox.question(self, '終了', '編集内容と分割点を破棄して終了しますか？')!=QMessageBox.Yes:
            e.ignore()


def smoke_test(editor):
    """Check the packaged Qt and audio libraries without an output device."""
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / '音声 test.wav'
        audio.save(path, np.zeros((2400, 1), dtype='float32'), 24000)
        editor.load(path, audio.read(path))
        editor.grab()
        if editor.w.rate != 48000 or editor.w.x.shape != (4800, 2):
            raise RuntimeError('FFmpeg conversion failed')
        audio.export(path.with_suffix('.flac'), editor.w.x, editor.w.rate, ())


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    editor = Editor()
    if sys.argv[1:] == ['--smoke-test']:
        smoke_test(editor)
        sys.exit(0)
    editor.show()
    if len(sys.argv)>1:
        editor.open_file(Path(sys.argv[1]))
    sys.exit(app.exec())

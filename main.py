import sys
import json
from bisect import bisect_right
import time
from pathlib import Path
import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QThread, QTimer, QSignalBlocker, QStandardPaths
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QGridLayout, QLabel, QPushButton, QSlider, QScrollBar, QFileDialog, QMessageBox,
    QInputDialog, QComboBox, QCheckBox, QDoubleSpinBox, QFrame)
import audio_engine as audio
from timeline import Wave, clock


STYLE = """
QWidget { background:#11161e; color:#e6edf5; font: 10pt "Yu Gothic UI"; }
QFrame#panel { background:#19212c; border:1px solid #2b3645; border-radius:12px; }
QLabel, QCheckBox, QSlider { background:transparent; }
QLabel#quiet { color:#9baec3; }
QLabel#brand { color:#59ddc4; font:bold 19pt "Segoe UI"; }
QLabel#title { font:bold 12pt "Yu Gothic UI"; }
QLabel#digits { font: bold 15pt "Consolas"; color:#69e4cc; }
QLabel#value { color:#81e5d3; font:11pt "Consolas"; }
QPushButton, QComboBox, QDoubleSpinBox { border:1px solid #394656; background:#242f3d; padding:6px 12px; border-radius:6px; }
QPushButton:hover, QComboBox:hover { background:#35475a; }
QPushButton:pressed { background:#435f76; }
QPushButton#primary { color:#09201e; background:#59ddc4; font-weight:bold; border-color:#59ddc4; }
QPushButton#primary:hover { background:#88f6da; }
QPushButton#mark { color:#ffbd80; }
QPushButton:disabled, QPushButton#primary:disabled { background:#202733; color:#68778a; border-color:#2e3845; }
QSlider::groove:horizontal { height:5px; background:#394656; border-radius:2px; }
QSlider::sub-page:horizontal { background:#50c9b6; border-radius:2px; }
QSlider::handle:horizontal { width:14px; margin:-5px 0; background:#dffbf6; border-radius:7px; }
QScrollBar:horizontal {height:11px; background:#11161e;}
QScrollBar::handle:horizontal {background:#44576d; border-radius:4px; min-width:22px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QCheckBox::indicator {width:14px; height:14px; border:1px solid #8295a9; border-radius:4px; background:#10161d;}
QCheckBox::indicator:checked {background:#59ddc4; border-color:#59ddc4;}
QToolTip {background:#263445; color:white;}
"""
DEFAULT = (0, 0, 0, 0, 280, 0, 0, 0)
PRESETS = {
    'フラット': DEFAULT,
    '女声（ナチュラル）': (4, 0, 0, 0, 280, 0, 0, 75),
    '女声（明るめ）': (6, 0, 0, 0, 280, 0, 0, 100),
    '女声（高さを維持）': (0, 0, 0, 0, 280, 0, 0, 75),
    '小さな声の妖精': (5, 4, 0, 8, 190, 12, 0, 0),
    '低い声': (-4, -3, 0, 0, 280, 0, 0, 0),
    '宇宙通信': (-2, 0, 87, 23, 160, 8, -3, 0),
    'ホール': (0, 0, 0, 12, 340, 48, -3, 0),
}


def label(text, style=''):
    item = QLabel(text)
    item.setObjectName(style)
    return item


def button(text, fn, style='', tip=''):
    b = QPushButton(text)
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


class Editor(QMainWindow):
    def __init__(self, preset_path=None):
        super().__init__()
        self.preset_path = preset_path or Path(QStandardPaths.writableLocation(
            QStandardPaths.GenericDataLocation)) / 'ToneCut' / 'presets.json'
        self.effects = ((DEFAULT, False),)
        self.syncing = False
        self.part_key = None
        self.setWindowTitle('ToneCut  |  音声エディター')
        self.resize(1160, 800)
        self.setAcceptDrops(True)
        self.task = self.clip = self.cached = self.started = None
        self.undo, self.redo = [], []
        self.body = QWidget()
        self.setCentralWidget(self.body)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(20, 14, 20, 12)
        layout.setSpacing(12)
        self.file = label('ファイル未選択', 'quiet')
        self.file.setMinimumWidth(90)
        self.single = button('書き出し', self.output)
        self.split = button('分割出力  (1)', lambda: self.output(True), 'primary')
        row(layout, label('ToneCut', 'brand'), button('＋  音声を開く', self.choose),
            button('デモ音源', self.demo), self.file, None, self.single, self.split)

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
        self.w.seek.connect(self.pause)
        self.w.zoomed.connect(self.zoom)
        track.addWidget(self.w, 1)
        self.scroll = QScrollBar(Qt.Horizontal)
        self.scroll.valueChanged.connect(self.pan)
        track.addWidget(self.scroll)
        self.boxes = []
        for i in range(2):
            box = QDoubleSpinBox()
            box.setDecimals(3)
            box.setSingleStep(.01)
            box.setSuffix(' 秒')
            box.setFixedWidth(132)
            box.setKeyboardTracking(False)
            box.valueChanged.connect(lambda v, j=i: self.range_change(j, v))
            self.boxes.append(box)
        self.duration = label('選択  0.000 秒', 'quiet')
        row(track, label('開始'), self.boxes[0], label('終了'), self.boxes[1], self.duration,
            None, button('全選択', self.select_all), button('選択解除', self.clear_selection),
            button('分割点を追加', self.mark, 'mark', 'カーソルまたは選択開始位置で分割  [S]'),
            button('分割点を解除', self.unmark, '', 'カーソルに一番近い分割点を削除'))
        self.back = button('元に戻す', lambda: self.history(False), '', 'Ctrl+Z')
        self.forward = button('やり直す', lambda: self.history(True), '', 'Ctrl+Y')
        self.cut = button('カット', lambda: self.edit('cut'), '', 'Ctrl+X')
        self.delete = button('削除', lambda: self.edit('delete'), '', 'Delete')
        self.keep = button('選択範囲を残す', lambda: self.edit('keep'))
        self.paste = button('貼り付け', lambda: self.edit('paste'), '', 'Ctrl+V')
        row(track, self.back, self.forward, None, self.cut, self.paste, self.delete, self.keep)

        fx = panel(layout)
        self.part = QComboBox()
        self.part.setFixedWidth(267)
        self.part.activated.connect(self.choose_part)
        self.listen = button('区間を試聴', self.listen_part)
        self.apply_all = button('全区間に適用', self.copy_all)
        self.bypass = QCheckBox('この区間を無効化')
        self.bypass.toggled.connect(self.invalidate)
        row(fx, label('エフェクト', 'title'), self.part, self.listen, self.bypass,
            None, self.apply_all, button('リセット', self.preset))
        self.presets = QComboBox()
        self.presets.setFixedWidth(245)
        self.presets.setPlaceholderText('カスタム')
        self.presets.textActivated.connect(self.preset)
        self.remove_btn = button('削除', self.delete_preset, '', '選択中のユーザープリセットを削除')
        self.save_btn = button('名前を付けて保存', self.save_preset)
        row(fx, label('プリセット', 'quiet'), self.presets, self.save_btn,
            self.remove_btn, None, label('波形下のオレンジ線が対象区間です', 'quiet'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(7)
        fx.addLayout(grid)
        self.sliders = []
        for i, (name, low, high, unit) in enumerate([
            ('女声ボイス', 0, 100, '%'), ('ピッチ', -12, 36, ' st'),
            ('フォルマント', -8, 8, ' st'), ('ロボットボイス', 0, 100, '%'),
            ('エコー', 0, 100, '%'), ('間隔', 60, 850, ' ms'),
            ('リバーブ', 0, 100, '%'), ('音量', -24, 12, ' dB')]):
            idx = [7, 0, 1, 2, 3, 4, 5, 6][i]
            slider = QSlider(Qt.Horizontal)
            slider.setAccessibleName(name)
            if idx == 7:
                slider.setToolTip('音の高さを保ち、声の響きと明るさを調整します。高さは「ピッチ」で変更できます。')
            slider.setRange(low, high)
            value = label('', 'value')
            value.setMinimumWidth(70)
            slider.valueChanged.connect(lambda v, l=value, u=unit: l.setText(f'{v}{u}'))
            slider.setValue(DEFAULT[idx])
            value.setText(f'{slider.value()}{unit}')
            slider.valueChanged.connect(self.invalidate)
            self.sliders.append((idx, slider))
            for col, item in enumerate([label(name), slider, value]):
                grid.addWidget(item, i%4, i//4*3+col)
        self.sliders = [s for _, s in sorted(self.sliders)]
        self.status = label('音声を開くか、デモ音源で操作をお試しください。', 'quiet')
        self.fmt = QComboBox()
        self.fmt.addItems(['WAV', 'FLAC', 'MP3'])
        row(layout, self.status, None, label('出力形式', 'quiet'), self.fmt)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        for key, action in [('Space', self.play), ('Ctrl+O', self.choose), ('Ctrl+Z', self.back.click),
                            ('Ctrl+Y', self.forward.click), ('Ctrl+X', self.cut.click), ('Ctrl+V', self.paste.click),
                            ('Delete', self.delete.click), ('S', self.mark), ('Ctrl+A', self.select_all)]:
            QShortcut(key, self.body, activated=lambda fn=action: fn() if not self.task else None)
        self.custom = {}
        self.load_presets()
        self.update_ui()

    def update_ui(self):
        w = self.w
        ready = w.x is not None
        self.sync_part()
        for item in (self.single, self.split, self.playbtn, *self.boxes):
            item.setEnabled(ready)
        for item in (self.cut, self.delete, self.keep):
            item.setEnabled(w.b>w.a)
        self.paste.setEnabled(self.clip is not None)
        self.back.setEnabled(bool(self.undo))
        self.forward.setEnabled(bool(self.redo))
        self.parts.setText(f'分割点  {len(w.marks)}')
        self.split.setText(f'分割出力  ({len(w.marks)+1})')
        if ready:
            self.counter.setText(clock(w.pos/w.rate))
            self.length.setText('/  '+clock(len(w.x)/w.rate))
            self.duration.setText(f'選択  {(w.b-w.a)/w.rate:.3f} 秒')
            for box, v in zip(self.boxes, [w.a, w.b]):
                with QSignalBlocker(box):
                    box.setMaximum(len(w.x)/w.rate)
                    box.setValue(v/w.rate)
            with QSignalBlocker(self.scroll):
                self.scroll.setRange(0, len(w.x)-w.span)
                self.scroll.setPageStep(w.span)
                self.scroll.setSingleStep(max(1, w.span//10))
                self.scroll.setValue(w.left)

    def pan(self, left):
        self.w.left = left
        self.w.refresh()

    def zoom(self, factor):
        w = self.w
        if w.x is None:
            return
        anchor = w.pos if w.left <= w.pos <= w.left+w.span else w.left+w.span//2
        w.span = min(len(w.x), max(480, int(w.span/factor)))
        self.pan(max(0, min(anchor-w.span//2, len(w.x)-w.span)))

    def range_change(self, index, value):
        self.pause()
        w = self.w
        v = min(len(w.x), round(value*w.rate))
        if index:
            w.b, w.a = v, min(v, w.a)
        else:
            w.a, w.b = v, max(v, w.b)
        w.pos = w.a
        self.update_ui()
        w.update()

    def select_all(self):
        w = self.w
        if w.x is not None:
            self.pause()
            w.pos = w.a = 0
            w.b = len(w.x)
            self.update_ui()
            w.update()

    def clear_selection(self):
        self.pause()
        self.w.a = self.w.b = self.w.pos
        self.update_ui()
        self.w.update()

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
        self.status.setText('波形をドラッグして範囲選択  •  Space  再生 / 一時停止  •  S  分割点')
        if task.error:
            QMessageBox.warning(self, '処理できませんでした', task.error)
        else:
            self.done(task.result)
        task.deleteLater()

    def replace_ok(self):
        return not self.undo or QMessageBox.question(self, '音声の切り替え',
            '現在の編集内容と分割点を破棄して開きますか？') == QMessageBox.Yes

    def choose(self):
        self.pause()
        path, _ = QFileDialog.getOpenFileName(self, '音声を開く', '',
            '音声 (*.wav *.mp3 *.flac *.ogg *.m4a *.aac *.opus *.aiff *.wma *.mp4);;すべて (*.*)')
        if path:
            self.open_file(Path(path))

    def open_file(self, path):
        if self.replace_ok():
            self.run('読み込み中…', lambda: audio.read(path), lambda data: self.load(path, data))

    def demo(self):
        if self.replace_ok():
            self.load(Path(QStandardPaths.writableLocation(QStandardPaths.MusicLocation)) / 'ToneCut Demo.wav', audio.demo())

    def load(self, path, data):
        self.pause()
        self.undo.clear()
        self.redo.clear()
        self.clip = self.cached = None
        self.path = path
        x, rate = data
        self.file.setTextFormat(Qt.PlainText)
        self.file.setText((path.name if len(path.name)<24 else path.stem[:18]+'…')+f'  ·  {rate/1000:g} kHz')
        self.file.setToolTip(str(path))
        self.effects = (self.effects[0],) if self.w.x is None else ((DEFAULT, False),)
        self.w.load(x, rate, (), 0)
        self.status.setText('波形をドラッグして範囲選択  •  Space  再生 / 一時停止  •  S  分割点')

    def dragEnterEvent(self, e):
        if not self.task and e.mimeData().hasUrls() and e.mimeData().urls()[0].isLocalFile():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if not self.task:
            self.open_file(Path(e.mimeData().urls()[0].toLocalFile()))

    def state(self):
        w = self.w
        return w.x, w.marks, w.pos, w.a, w.b, self.effects

    def record(self):
        self.pause()
        self.undo.append(self.state())
        self.redo.clear()
        while len(self.undo)>1 and (len(self.undo)>60 or sum(
                {id(s[0]):s[0].nbytes for s in self.undo}.values())>512*1024**2):
            self.undo.pop(0)

    def history(self, forward):
        self.pause()
        src, dst = (self.redo, self.undo) if forward else (self.undo, self.redo)
        if src:
            dst.append(self.state())
            x, marks, pos, a, b, self.effects = src.pop()
            self.cached = None
            self.w.load(x, self.w.rate, marks, pos)
            self.w.a, self.w.b = a, b
            self.update_ui()
            self.w.update()

    def edit(self, mode):
        w = self.w
        a, b = (w.a, w.b) if w.a<w.b else (w.pos, w.pos)
        if mode != 'paste' and a==b:
            return
        if mode in ('delete','cut') and b-a==len(w.x):
            self.status.setText('音声全体は削除できません。残す部分を指定してください。')
            return
        self.record()
        bounds = (0, *w.marks, len(w.x))
        def pieces(start, end):
            return [(min(end, v)-max(start, u), fx) for u, v, fx in
                    zip(bounds, bounds[1:], self.effects) if u<end and v>start and end>start]
        if mode=='keep':
            x = w.x[a:b].copy()
            pieces_out = pieces(a, b)
            pos = 0
        else:
            if mode=='cut':
                self.clip = w.x[a:b].copy()
                self.clip_parts = pieces(a, b)
            chunk = self.clip if mode=='paste' else w.x[:0]
            x = np.concatenate([w.x[:a], chunk, w.x[b:]])
            pieces_out = pieces(0, a)
            def append_parts(other, preserve_boundary):
                if not other:
                    return
                if pieces_out and not preserve_boundary and pieces_out[-1][1] == other[0][1]:
                    size, fx = pieces_out.pop()
                    pieces_out.append((size+other[0][0], fx))
                    other = other[1:]
                pieces_out.extend(other)
            if mode=='paste':
                append_parts(self.clip_parts, a in w.marks)
            append_parts(pieces(b, len(w.x)), b in w.marks or (a in w.marks and mode!='paste'))
            pos = a+len(chunk)
        self.effects = tuple(fx for size, fx in pieces_out)
        marks = tuple(int(m) for m in np.cumsum([size for size, fx in pieces_out])[:-1])
        self.cached = None
        w.load(x, w.rate, marks, pos)

    def mark(self):
        w = self.w
        if w.x is None:
            return
        if not 0<w.pos<len(w.x) or w.pos in w.marks:
            self.status.setText('先頭・末尾・既存の分割点以外の位置をクリックしてください。')
            return
        self.record()
        i = bisect_right(w.marks, w.pos)
        self.effects = self.effects[:i+1] + self.effects[i:]
        self.cached = None
        w.marks = tuple(sorted((*w.marks, w.pos)))
        self.status.setText(f'{clock(w.pos/w.rate)} に分割点を追加しました。')
        self.update_ui()
        w.update()

    def unmark(self):
        w = self.w
        if w.marks:
            self.record()
            near = min(w.marks, key=lambda m: abs(m-w.pos))
            i = w.marks.index(near)
            self.effects = self.effects[:i+1] + self.effects[i+2:]
            self.cached = None
            w.marks = tuple(m for m in w.marks if m!=near)
            self.status.setText('分割点を解除し、左側の設定で結合しました。')
            self.update_ui()
            w.update()

    def index(self):
        return bisect_right(self.w.marks, self.w.a)

    def sync_part(self):
        w = self.w
        ready = w.x is not None
        for widget in (self.part, self.listen):
            widget.setEnabled(ready)
        self.apply_all.setEnabled(bool(w.marks))
        key = (w.marks, len(w.x), w.rate) if ready else None
        if key != self.part_key:
            self.part_key = key
            self.part.clear()
            for i, (a, b) in enumerate(zip((0, *w.marks), (*w.marks, len(w.x))), 1):
                self.part.addItem(f'区間 {i:02}    {clock(a/w.rate)}  –  {clock(b/w.rate)}')
        i = self.index()
        if ready:
            self.part.setCurrentIndex(i)
            w.active = (w.marks[i-1] if i else 0, w.marks[i] if i<len(w.marks) else len(w.x))
        settings, disabled = self.effects[i]
        self.syncing = True
        for s, value in zip(self.sliders, settings):
            s.setValue(value)
        self.bypass.setChecked(disabled)
        self.syncing = False
        self.match_preset(settings)

    def choose_part(self, i):
        if i < 0:
            return
        self.pause()
        w = self.w
        w.pos = w.a = (0, *w.marks)[i]
        w.b = (*w.marks, len(w.x))[i]
        self.pan(min(w.a, len(w.x)-w.span))

    def listen_part(self):
        self.choose_part(self.index())
        w = self.w
        settings, disabled = self.effects[self.index()]
        if self.cached is not None or disabled or settings == DEFAULT:
            self.start_audio(w.x if self.cached is None else self.cached)
            return
        data, rate, offset = w.x[w.a:w.b], w.rate, w.a
        self.run('選択した区間を処理中…', lambda: audio.render(data, rate, settings),
                 lambda y: self.start_audio(y, offset))

    def set_effect(self, value, all_parts=False):
        i = self.index()
        updated = ((value,)*len(self.effects) if all_parts else
                   self.effects[:i]+(value,)+self.effects[i+1:])
        if self.effects != updated:
            if self.w.x is not None:
                self.record()
            self.effects = updated
            self.cached = None
            self.update_ui()

    def copy_all(self):
        self.set_effect(self.effects[self.index()], True)
        self.status.setText('現在の設定を全区間に適用しました。')

    def load_presets(self):
        if self.preset_path.exists():
            try:
                data = json.loads(self.preset_path.read_text(encoding='utf-8'))
                if not isinstance(data, dict):
                    raise ValueError
                for name, values in data.items():
                    if (not name.strip() or name in PRESETS or not isinstance(values, list)
                            or len(values)!=len(self.sliders)
                            or not all(type(v) is int and s.minimum()<=v<=s.maximum()
                                       for s, v in zip(self.sliders, values))):
                        raise ValueError
                    self.custom[name] = tuple(values)
            except (OSError, ValueError):
                self.status.setText('保存済みプリセットを読み込めません。ファイルを確認してください。')
                self.save_btn.setEnabled(False)
        self.refresh_presets()

    def refresh_presets(self):
        self.bank = {**PRESETS, **self.custom}
        self.presets.clear()
        self.presets.addItems(list(self.bank))
        self.match_preset(self.effects[self.index()][0])

    def match_preset(self, settings):
        current = self.presets.currentText()
        if self.bank.get(current)!=settings:
            name = next((n for n in reversed(self.bank) if self.bank[n]==settings), '')
            self.presets.setCurrentIndex(self.presets.findText(name))
        self.remove_btn.setEnabled(self.save_btn.isEnabled() and self.presets.currentText() in self.custom)

    def write_presets(self, data):
        try:
            path = self.preset_path
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            tmp.replace(path)
        except OSError as exc:
            QMessageBox.warning(self, 'プリセットを保存できません', str(exc))
            return False
        self.custom = data
        self.refresh_presets()
        return True

    def save_preset(self):
        self.pause()
        name, ok = QInputDialog.getText(self, 'プリセットを保存', '設定名（1～40文字）')
        if not ok:
            return
        name = name.strip()
        if not 1<=len(name)<=40 or name in PRESETS:
            QMessageBox.warning(self, '設定名', '1～40文字で、標準プリセット以外の名前を指定してください。')
            return
        if name in self.custom and QMessageBox.question(self, '上書き', f'「{name}」を上書きしますか？')!=QMessageBox.Yes:
            return
        settings = self.effects[self.index()][0]
        if self.write_presets({**self.custom, name: settings}):
            self.presets.setCurrentText(name)
            self.match_preset(settings)
            self.status.setText('プリセットを保存しました。')

    def delete_preset(self):
        name = self.presets.currentText()
        if name in self.custom and QMessageBox.question(self, 'プリセットの削除',
                f'「{name}」を削除しますか？ 適用した区間の設定は残ります。')==QMessageBox.Yes:
            self.write_presets({k:v for k,v in self.custom.items() if k!=name})

    def preset(self, name='フラット'):
        self.set_effect((self.bank[name], False))
        self.presets.setCurrentText(name)
        self.match_preset(self.bank[name])

    def invalidate(self):
        if not self.syncing:
            self.set_effect((tuple(s.value() for s in self.sliders), self.bypass.isChecked()))

    def processed(self, callback):
        if self.cached is not None:
            callback(self.cached)
            return
        effects, marks = self.effects, self.w.marks
        x, rate = self.w.x, self.w.rate
        if all(disabled or cfg==DEFAULT for cfg, disabled in effects):
            callback(x)
            return

        def accept(y):
            self.cached = y
            callback(y)
        self.run('エフェクトを処理中…', lambda: audio.render_parts(x, rate, marks, effects), accept)

    def pause(self):
        if self.started is not None:
            self.timer.stop()
            sd.stop()
            self.started = None
            self.playbtn.setText('▶  再生')

    def stop(self):
        self.pause()
        self.w.pos = self.w.a
        if self.w.x is not None and not self.w.left <= self.w.pos <= self.w.left+self.w.span:
            self.pan(min(self.w.pos, len(self.w.x)-self.w.span))
        self.update_ui()
        self.w.update()

    def play(self):
        if self.started is not None:
            self.pause()
        elif self.w.x is not None:
            self.processed(self.start_audio)

    def start_audio(self, y, offset=0):
        w = self.w
        self.end = w.b if w.a<w.b else len(y)
        if w.pos>=self.end or w.pos<w.a:
            w.pos = w.a if w.a<self.end else 0
        self.origin = w.pos
        try:
            sd.play(y[w.pos-offset:self.end-offset], w.rate)
        except Exception as exc:
            QMessageBox.warning(self, '再生デバイスを確認してください', str(exc))
            return
        self.started = time.monotonic()
        self.playbtn.setText('Ⅱ  一時停止')
        self.timer.start(25)

    def tick(self):
        w = self.w
        w.pos = min(self.end, self.origin+round((time.monotonic()-self.started)*w.rate))
        if not sd.get_stream().active:
            self.stop()
            return
        if not w.left<=w.pos<=w.left+w.span:
            self.pan(min(w.pos, len(w.x)-w.span))
        self.counter.setText(clock(w.pos/w.rate))
        w.update()

    def output(self, split=False):
        self.pause()
        ext = '.'+self.fmt.currentText().lower()
        base = self.path.with_name(self.path.stem+('_parts' if split else '_edit')).absolute()
        if split:
            parent = QFileDialog.getExistingDirectory(self, '分割ファイルの保存先を選択（専用フォルダーを自動作成）', str(base.parent))
            if not parent:
                return
            base = Path(parent) / base.name
        i, target = 1, base
        while Path(str(target)+ext).exists() or target.exists():
            i += 1
            target = base.with_name(base.name+f'_{i}')
        name = str(target)+ext
        if not split:
            name, _ = QFileDialog.getSaveFileName(self, '音声を書き出す',
                name, f'{ext.upper()[1:]} (*{ext})', options=QFileDialog.DontConfirmOverwrite)
        if not name:
            return
        path = Path(name if name.lower().endswith(ext) else name+ext)
        dest = path.with_suffix('') if split else path
        if dest.exists():
            QMessageBox.warning(self, '保存先', '同名のファイルまたはフォルダーがあります。別の名前を選んでください。')
            return
        marks = self.w.marks if split else None
        rate = self.w.rate
        count = 1+len(marks or ())
        def write(y):
            self.run('書き出し中…', lambda: audio.export(path, y, rate, marks),
                     lambda result: QMessageBox.information(self, '書き出し完了', f'{count} ファイルを保存しました。\n{result}'))
        self.processed(write)

    def closeEvent(self, e):
        if self.task:
            e.ignore()
            return
        self.pause()
        if self.undo and QMessageBox.question(self, '終了', '編集内容と分割点を破棄して終了しますか？')!=QMessageBox.Yes:
            e.ignore()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    editor = Editor()
    editor.show()
    if len(sys.argv)>1:
        editor.open_file(Path(sys.argv[1]))
    sys.exit(app.exec())

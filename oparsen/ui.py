import logging, re, sys, time
from pathlib import Path
import numpy as np
import pyqtgraph as pg
import qtawesome as qta
import soundfile as sf
from PyQt6.QtCore import QRect, QSettings, QSize, Qt, QThreadPool, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QIcon, QKeySequence, QLinearGradient, QPainter, QPixmap, QShortcut, QSyntaxHighlighter, QTextCharFormat
from PyQt6.QtWidgets import *
from . import audio
from .core import Store, home, setup_logging
from .engines import Cloner, Kokoro, download, parse_markup, pretty_voice
from .jobs import Job

ICON_PATH = Path(__file__).parent / "assets" / "icon.png"

QSS = """
QWidget{background:#18181b;color:#e4e4e7;font-family:"Segoe UI",sans-serif;font-size:13px}
QMainWindow::separator{background:#2b2b33;width:1px;height:1px}
QLabel{color:#a1a1aa;font-size:12px;font-weight:500}
QPlainTextEdit,QComboBox,QDoubleSpinBox,QListWidget{background:#1e1e23;color:#e4e4e7;border:1px solid #2b2b33;border-radius:6px;padding:6px 8px;selection-background-color:#3b82f6}
QPlainTextEdit:focus,QComboBox:focus,QDoubleSpinBox:focus,QListWidget:focus{border:1px solid #3b82f6}
QComboBox::drop-down{border:0;width:20px}
QListWidget::item{padding:2px 4px;border-radius:4px}
QListWidget::item:hover{background:#27272e}
QListWidget::item:selected{background:#2e3440;color:#ffffff}
QPushButton{background:#27272e;color:#e4e4e7;border:1px solid #32323c;border-radius:6px;padding:4px 10px;min-height:20px;font-size:12px;font-weight:500}
QPushButton:hover{background:#32323c;border:1px solid #454554}
QPushButton:pressed{background:#202026}
QPushButton:disabled{background:#1e1e23;color:#52525b;border:1px solid #27272e}
QPushButton:focus{border:1px solid #3b82f6}
QPushButton#primary{background:#3b82f6;color:#ffffff;border:1px solid #3b82f6;font-weight:600}
QPushButton#primary:hover{background:#2563eb;border:1px solid #2563eb}
QPushButton#primary:pressed{background:#1d4ed8}
QPushButton#primary:disabled{background:#1e293b;color:#64748b;border:1px solid #1e293b}
QToolTip{background:#27272e;color:#e4e4e7;border:1px solid #3f3f46;border-radius:4px;padding:4px 8px;font-size:12px}
QProgressBar{border:0;background:#27272e;max-height:4px;border-radius:2px}
QProgressBar::chunk{background:#3b82f6;border-radius:2px}
QStatusBar{background:#141418;color:#9ca3af;border-top:1px solid #2b2b33;font-size:12px}
QScrollBar:vertical{background:transparent;width:8px;margin:0}
QScrollBar::handle:vertical{background:#32323c;border-radius:4px;min-height:24px}
QScrollBar::handle:vertical:hover{background:#454554}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QSplitter::handle{background:#2b2b33;border-radius:1px}
QSplitter::handle:horizontal{width:3px;margin:4px 2px}
QSplitter::handle:vertical{height:3px;margin:2px 4px}
QSplitter::handle:hover{background:#3b82f6}
QMenuBar{background:#141418;color:#e4e4e7;border-bottom:1px solid #2b2b33;padding:2px 6px;font-size:12px}
QMenuBar::item{background:transparent;padding:4px 10px;border-radius:4px}
QMenuBar::item:selected{background:#27272e}
QMenu{background:#1e1e23;color:#e4e4e7;border:1px solid #32323c;border-radius:6px;padding:4px}
QMenu::item{padding:6px 24px 6px 10px;border-radius:4px}
QMenu::item:selected{background:#3b82f6;color:#ffffff}
QMenu::separator{height:1px;background:#2b2b33;margin:4px 8px}
"""

class MarkupHighlighter(QSyntaxHighlighter):
    def __init__(self, parent):
        super().__init__(parent)
        self.tag_fmt = QTextCharFormat()
        self.tag_fmt.setForeground(QColor("#60a5fa"))
        self.tag_fmt.setFontWeight(QFont.Weight.Bold)
        self.pause_fmt = QTextCharFormat()
        self.pause_fmt.setForeground(QColor("#f59e0b"))
        self.pause_fmt.setFontWeight(QFont.Weight.Bold)
        self.voice_fmt = QTextCharFormat()
        self.voice_fmt.setForeground(QColor("#34d399"))
        self.voice_fmt.setFontWeight(QFont.Weight.Bold)
        self.rx = re.compile(r"\[[^\[\]]+\]")

    def highlightBlock(self, text):
        for m in self.rx.finditer(text):
            tag = m.group(0).lower()
            if tag.startswith("[voice:") or tag.startswith("[end:") or "speed:" in tag:
                fmt = self.voice_fmt
            elif "pause" in tag or "break" in tag:
                fmt = self.pause_fmt
            else:
                fmt = self.tag_fmt
            self.setFormat(m.start(), m.end() - m.start(), fmt)

class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)
    def paintEvent(self, event):
        self.editor.paint_gutter(event)

class CodeEditor(QPlainTextEdit):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.gutter = LineNumberArea(self)
        self.blockCountChanged.connect(lambda _: self.setViewportMargins(self.gutter_width(), 0, 0, 0))
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self.gutter.update)
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def gutter_width(self):
        digits = max(2, len(str(self.blockCount())))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter(self, rect, dy):
        if dy: self.gutter.scroll(0, dy)
        else: self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def mouseMoveEvent(self, event):
        c = self.cursorForPosition(event.pos())
        txt, pos = c.block().text(), c.positionInBlock()
        on_tag = any(m.start() <= pos <= m.end() for m in re.finditer(r"\[voice:[^\[\]]+\]", txt, re.I))
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if on_tag else Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            c = self.cursorForPosition(event.pos())
            txt, pos = c.block().text(), c.positionInBlock()
            for m in re.finditer(r"\[voice:[^\[\]]+\]", txt, re.I):
                if m.start() <= pos <= m.end():
                    if hasattr(self.window(), "edit_voice_tag"):
                        self.window().edit_voice_tag(c.block().position() + m.start(), c.block().position() + m.end(), m.group(0))
                        return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        c = self.textCursor()
        txt = c.block().text()
        pos = c.positionInBlock()
        for m in re.finditer(r"\[(?:voice|end):[^\[\]]+\]", txt, re.I):
            if m.start() < pos < m.end() or (event.key() == Qt.Key.Key_Backspace and pos == m.end()) or (event.key() == Qt.Key.Key_Delete and pos == m.start()):
                if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
                    c.setPosition(c.block().position() + m.start())
                    c.setPosition(c.block().position() + m.end(), c.MoveMode.KeepAnchor)
                    c.removeSelectedText()
                    self.setTextCursor(c)
                return
        super().keyPressEvent(event)

    def paint_gutter(self, event):
        p = QPainter(self.gutter)
        p.fillRect(event.rect(), QColor("#18181b"))
        p.setPen(QColor("#2b2b33"))
        p.drawLine(self.gutter.width() - 1, event.rect().top(), self.gutter.width() - 1, event.rect().bottom())
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bot = top + round(self.blockBoundingRect(block).height())
        cur = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bot >= event.rect().top():
                p.setPen(QColor("#e4e4e7") if num == cur else QColor("#6b7280"))
                p.drawText(0, top, self.gutter.width() - 6, self.fontMetrics().height(), Qt.AlignmentFlag.AlignRight, str(num + 1))
            block = block.next()
            top = bot
            bot = top + round(self.blockBoundingRect(block).height())
            num += 1

class MiniSpectrum(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(56, 24)
        self.bars = [0.15] * 8
        self.active = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def set_active(self, on):
        self.active = on
        if on and not self.timer.isActive():
            self.timer.start(60)
        elif not on:
            self.timer.stop()
            self.bars = [0.15] * 8
            self.update()

    def _tick(self):
        self.bars = [float(np.random.uniform(0.2, 1.0)) for _ in self.bars]
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        grad = QLinearGradient(0, self.height(), 0, 0)
        grad.setColorAt(0.0, QColor("#1080E0"))
        grad.setColorAt(0.5, QColor("#706090"))
        grad.setColorAt(1.0, QColor("#F04030"))
        p.setBrush(grad); p.setPen(Qt.PenStyle.NoPen)
        w = 4; gap = 3
        for i, h in enumerate(self.bars):
            bh = max(3, int(h * (self.height() - 4)))
            p.drawRoundedRect(i * (w + gap), self.height() - bh - 2, w, bh, 2, 2)

class SetupDialog(QDialog):
    def __init__(self, settings, parent=None, require_terms=True):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Oparsen Setup & Preferences")
        self.setFixedWidth(480)
        lay = QVBoxLayout(self); lay.setSpacing(12); lay.setContentsMargins(20, 20, 20, 20)

        lay.addWidget(QLabel("Storage Folder (models, voices, exports)"))
        row = QHBoxLayout(); row.setSpacing(6)
        self.path_edit = QLineEdit(settings.value("storage/folder", str(home())))
        self.path_edit.setStyleSheet("background:#1e1e23;color:#e4e4e7;border:1px solid #2b2b33;border-radius:6px;padding:6px 8px")
        browse = QPushButton(qta.icon("fa5s.folder-open", color="#e4e4e7"), " Browse")
        browse.clicked.connect(self.pick_folder)
        row.addWidget(self.path_edit, 1); row.addWidget(browse)
        lay.addLayout(row)

        terms_box = QPlainTextEdit(readOnly=True)
        terms_box.setMaximumHeight(110)
        terms_box.setPlainText(
            "Oparsen Terms & Conditions:\n"
            "1. You are responsible for ensuring you have explicit permission before cloning any speaker's voice.\n"
            "2. Models and generated audio are stored locally in your chosen storage folder.\n"
            "3. Third-party model licenses (Kokoro ONNX) apply to downloaded weights."
        )
        lay.addWidget(terms_box)

        self.accept_cb = QCheckBox("I grant storage permission and accept the Terms & Conditions")
        self.accept_cb.setChecked(bool(settings.value("app/terms_accepted", False, type=bool)))
        lay.addWidget(self.accept_cb)

        btns = QHBoxLayout(); btns.addStretch()
        ok = QPushButton("Continue"); ok.setObjectName("primary")
        ok.clicked.connect(lambda: self.save(require_terms))
        btns.addWidget(ok)
        lay.addLayout(btns)

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose Storage Folder", self.path_edit.text())
        if d: self.path_edit.setText(d)

    def save(self, require_terms):
        if require_terms and not self.accept_cb.isChecked():
            QMessageBox.warning(self, "Oparsen", "Please accept the Terms & Conditions to continue.")
            return
        p = Path(self.path_edit.text().strip() or str(home()))
        p.mkdir(parents=True, exist_ok=True)
        self.settings.setValue("storage/folder", str(p))
        self.settings.setValue("app/terms_accepted", self.accept_cb.isChecked())
        self.accept()

class AlertDialog(QDialog):
    def __init__(self, title, message, kind="info", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.setMaximumWidth(520)
        colors = {"info": "#3b82f6", "warning": "#f59e0b", "error": "#ef4444", "confirm": "#3b82f6"}
        icons = {"info": "fa5s.info-circle", "warning": "fa5s.exclamation-triangle", "error": "fa5s.times-circle", "confirm": "fa5s.question-circle"}
        lay = QVBoxLayout(self); lay.setContentsMargins(20, 20, 20, 16); lay.setSpacing(14)
        body = QHBoxLayout(); body.setSpacing(12)
        ico = QLabel()
        ico.setPixmap(qta.icon(icons.get(kind, "fa5s.info-circle"), color=colors.get(kind, "#3b82f6")).pixmap(28, 28))
        ico.setAlignment(Qt.AlignmentFlag.AlignTop)
        msg = QLabel(message); msg.setWordWrap(True); msg.setStyleSheet("color:#e4e4e7;font-size:13px;font-weight:400")
        body.addWidget(ico); body.addWidget(msg, 1)
        lay.addLayout(body)
        btns = QHBoxLayout(); btns.addStretch(); btns.setSpacing(8)
        if kind == "confirm":
            no = QPushButton("Cancel"); no.clicked.connect(self.reject); btns.addWidget(no)
            yes = QPushButton("Confirm"); yes.setObjectName("primary"); yes.clicked.connect(self.accept); btns.addWidget(yes)
        else:
            ok = QPushButton("OK"); ok.setObjectName("primary"); ok.clicked.connect(self.accept); btns.addWidget(ok)
        lay.addLayout(btns)

    @staticmethod
    def show_msg(parent, title, message, kind="info"):
        return AlertDialog(title, message, kind, parent).exec() == QDialog.DialogCode.Accepted

LANG_NAMES = {
    "a": "American English", "b": "British English", "j": "Japanese",
    "z": "Mandarin", "e": "Spanish", "f": "French",
    "h": "Hindi", "i": "Italian", "p": "Portuguese",
}

class SpeedControl(QWidget):
    valueChanged = pyqtSignal(float)
    def __init__(self, value=1.0, parent=None):
        super().__init__(parent)
        self._val = round(float(value), 1)
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(2)
        self.minus = QPushButton(qta.icon("fa5s.minus", color="#e4e4e7"), ""); self.minus.setFixedSize(24, 24)
        self.minus.setIconSize(QSize(10, 10)); self.minus.setStyleSheet("padding:0"); self.minus.setToolTip("Decrease speed")
        self.lbl = QLabel(f"{self._val:.1f}×"); self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter); self.lbl.setFixedWidth(40)
        self.lbl.setStyleSheet("color:#e4e4e7;font-size:12px;font-weight:600")
        self.plus = QPushButton(qta.icon("fa5s.plus", color="#e4e4e7"), ""); self.plus.setFixedSize(24, 24)
        self.plus.setIconSize(QSize(10, 10)); self.plus.setStyleSheet("padding:0"); self.plus.setToolTip("Increase speed")
        self.minus.clicked.connect(lambda: self.setValue(self._val - 0.1))
        self.plus.clicked.connect(lambda: self.setValue(self._val + 0.1))
        lay.addWidget(self.minus); lay.addWidget(self.lbl); lay.addWidget(self.plus)
    def value(self): return self._val
    def setValue(self, v):
        nv = round(min(2.0, max(0.5, float(v))), 1)
        if nv != self._val:
            self._val = nv; self.lbl.setText(f"{nv:.1f}×"); self.valueChanged.emit(nv)

class VoiceModal(QDialog):
    def __init__(self, voices, kokoro, settings, on_insert, on_select, parent=None):
        super().__init__(parent)
        self.voices, self.kokoro, self.settings = voices, kokoro, settings
        self.on_insert, self.on_select = on_insert, on_select
        self.pool = QThreadPool(); self.pool.setMaxThreadCount(1)
        self.favs = set(settings.value("voices/favorites", [], type=list))
        self.setWindowTitle("Voice Studio & Picker")
        self.resize(620, 480)

        lay = QVBoxLayout(self); lay.setContentsMargins(16, 16, 16, 16); lay.setSpacing(10)
        hdr = QHBoxLayout(); hdr.setSpacing(10)
        ico = QLabel()
        if ICON_PATH.exists():
            ico.setPixmap(QPixmap(str(ICON_PATH)).scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        hdr.addWidget(ico)
        hdr.addWidget(QLabel("Choose, preview, favorite, or insert multiple voices into your script"), 1)
        self.stop_btn = QPushButton(qta.icon("fa5s.stop", color="#e4e4e7"), " Stop Preview")
        self.stop_btn.clicked.connect(self.stop_preview)
        hdr.addWidget(self.stop_btn)
        lay.addLayout(hdr)

        flt = QHBoxLayout(); flt.setSpacing(6)
        self.search = QLineEdit(placeholderText="Search voices…")
        self.search.setStyleSheet("background:#1e1e23;color:#e4e4e7;border:1px solid #2b2b33;border-radius:6px;padding:5px 8px")
        self.lang_cb = QComboBox(); self.lang_cb.addItem("All Languages", "")
        for k, v in LANG_NAMES.items(): self.lang_cb.addItem(v, k)
        self.gen_cb = QComboBox(); self.gen_cb.addItems(["All Genders", "Female", "Male"])
        self.fav_cb = QCheckBox("★ Favorites")
        self.spd_sb = SpeedControl(1.0)
        for w in (self.search, self.lang_cb, self.gen_cb, self.fav_cb):
            if hasattr(w, "textChanged"): w.textChanged.connect(self.populate)
            elif hasattr(w, "currentIndexChanged"): w.currentIndexChanged.connect(self.populate)
            else: w.toggled.connect(self.populate)
        flt.addWidget(self.search, 1); flt.addWidget(self.lang_cb); flt.addWidget(self.gen_cb)
        flt.addWidget(self.fav_cb); flt.addWidget(QLabel("Speed:")); flt.addWidget(self.spd_sb)
        lay.addLayout(flt)

        self.list = QListWidget(); self.list.setSpacing(4)
        self._prev_btns = []
        self._job = None
        lay.addWidget(self.list, 1)
        self.populate()

    def populate(self):
        self.list.clear()
        self._prev_btns.clear()
        q = self.search.text().strip().lower()
        lg = self.lang_cb.currentData()
        gd = self.gen_cb.currentText()
        only_fav = self.fav_cb.isChecked()
        for v in self.voices:
            if q and q not in v.lower(): continue
            if lg and not v.startswith(lg): continue
            if gd == "Female" and (len(v) < 2 or v[1] != "f"): continue
            if gd == "Male" and (len(v) < 2 or v[1] != "m"): continue
            if only_fav and v not in self.favs: continue
            item = QListWidgetItem(); item.setSizeHint(QSize(0, 38))
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(8, 6, 8, 6); rl.setSpacing(6)
            fav_btn = QPushButton("★" if v in self.favs else "☆")
            fav_btn.setFixedSize(26, 26)
            fav_btn.setStyleSheet(f"color:{'#f59e0b' if v in self.favs else '#71717a'};padding:0")
            fav_btn.clicked.connect(lambda _, name=v: self.toggle_fav(name))
            rl.addWidget(fav_btn)
            rl.addWidget(QLabel(pretty_voice(v)), 1)
            prev_btn = QPushButton(qta.icon("fa5s.play", color="#e4e4e7"), ""); prev_btn.setFixedSize(26, 26); prev_btn.setToolTip("Preview voice")
            prev_btn.clicked.connect(lambda _, name=v: self.preview(name))
            self._prev_btns.append(prev_btn)
            ins_btn = QPushButton(qta.icon("fa5s.plus", color="#ffffff"), " Add"); ins_btn.setObjectName("primary")
            ins_btn.setToolTip("Add voice & optional text to editor")
            ins_btn.clicked.connect(lambda _, name=v: self.add_voice_prompt(name))
            sel_btn = QPushButton("Default"); sel_btn.setToolTip("Set as default voice")
            sel_btn.clicked.connect(lambda _, name=v: (self.on_select(name), self.accept()))
            rl.addWidget(prev_btn); rl.addWidget(ins_btn); rl.addWidget(sel_btn)
            item.setSizeHint(QSize(0, max(48, row.sizeHint().height() + 8)))
            self.list.addItem(item); self.list.setItemWidget(item, row)

    def add_voice_prompt(self, name):
        dlg = QDialog(self); dlg.setWindowTitle(f"Add {pretty_voice(name)}"); dlg.setFixedWidth(420)
        lay = QVBoxLayout(dlg); lay.setContentsMargins(16, 16, 16, 16); lay.setSpacing(10)
        lay.addWidget(QLabel("Emotion / Delivery (optional):"))
        emo_cb = QComboBox()
        emo_cb.addItems(["None", "[excited]", "[cheerful]", "[laugh]", "[whisper]", "[sad]", "[angry]", "[sarcastic]", "[humorous]", "[calm]"])
        lay.addWidget(emo_cb)
        lay.addWidget(QLabel("Text for this voice (leave blank to insert tag only):"))
        txt = QPlainTextEdit(placeholderText="Type what this voice should say…"); txt.setMaximumHeight(90)
        lay.addWidget(txt)
        wrap_cb = QCheckBox(f"Append [end:voice:{name}] after text"); wrap_cb.setChecked(True)
        lay.addWidget(wrap_cb)
        btns = QHBoxLayout(); btns.addStretch()
        ok = QPushButton("Insert"); ok.setObjectName("primary"); ok.clicked.connect(dlg.accept)
        btns.addWidget(ok); lay.addLayout(btns)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            emo = "" if emo_cb.currentText() == "None" else f"{emo_cb.currentText()} "
            body = f"{emo}{txt.toPlainText().strip()}".strip()
            self.on_insert(name, self.spd_sb.value(), body, wrap_cb.isChecked())
            self.accept()

    def toggle_fav(self, name):
        if name in self.favs: self.favs.remove(name)
        else: self.favs.add(name)
        self.settings.setValue("voices/favorites", sorted(self.favs))
        self.populate()

    def stop_preview(self):
        if self._job:
            self._job.stop.set()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass

    def preview(self, name):
        self.stop_preview()
        self.pool.waitForDone(1000)
        for b in self._prev_btns: b.setEnabled(False)
        spd = self.spd_sb.value()
        sample = f"Hello! I am {name.replace('_', ' ')}, ready to bring your script to life."
        self._job = Job(lambda j: self.kokoro.generate(j, sample, name, spd))
        def play_res(res):
            try:
                import sounddevice as sd
                x, sr = res
                sd.play(x, sr)
            except Exception as e:
                AlertDialog.show_msg(self, "Preview Error", str(e), "error")
        self._job.signals.done.connect(play_res)
        self._job.signals.failed.connect(lambda m: AlertDialog.show_msg(self, "Preview Error", m, "error"))
        self._job.signals.finished.connect(lambda: [b.setEnabled(True) for b in self._prev_btns])
        self.pool.start(self._job)

    def closeEvent(self, event):
        self.stop_preview(); super().closeEvent(event)

class Window(QMainWindow):
    def __init__(self, store=None):
        super().__init__()
        self.store, self.kokoro, self.cloner = store or Store(), Kokoro(), Cloner()
        self.tray = QSystemTrayIcon(QIcon(str(ICON_PATH)) if ICON_PATH.exists() else QIcon(), self)
        self.tray.show()
        self.pool = QThreadPool(); self.pool.setMaxThreadCount(1)
        self.job, self.x, self.sr = None, np.zeros(0, np.float32), 24000
        self.undo, self.redo, self.busy_off = [], [], []
        self.setWindowTitle("Oparsen : Windows Version 1.0.0.2026 . 90Smarter . Untitled")
        self.current_file = None
        self.setMinimumSize(640, 440)
        self.setAcceptDrops(True)
        self.settings = QSettings("Oparsen", "Oparsen")
        geometry = self.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            self.resize(1100, 700)

        self.text = CodeEditor(placeholderText="Type or paste text. Use [excited], [whisper], [pause 0.5s] for expression.")
        self.highlighter = MarkupHighlighter(self.text.document())
        self.voice = QComboBox(); self.voice.addItems(["af_heart"])
        self.speed = SpeedControl(1.0)
        self.history = QListWidget()
        self.history.itemDoubleClicked.connect(lambda i: self.text.setPlainText(i.data(Qt.ItemDataRole.UserRole)))
        self.plot = pg.PlotWidget(background="#1e1e23"); self.plot.hideAxis("left")
        self.plot.setMouseEnabled(y=False); self.plot.setLabel("bottom", "Seconds")
        self.region = pg.LinearRegionItem(brush=(59, 130, 246, 45))
        self.bar = QProgressBar(textVisible=False)

        self.est_label = QLabel("Est: 0.0s")
        self.est_label.setStyleSheet("color:#9ca3af;font-size:12px;padding:0 6px")
        row = QHBoxLayout(); row.setSpacing(6)
        self.voice.hide()
        add_voice_btn = self.button("Add Voice", "fa5s.plus", self.open_voice_modal, True, tooltip="Choose, preview, or insert voices")
        row.addWidget(add_voice_btn)
        row.addWidget(self.speed); row.addWidget(self.est_label); row.addStretch()
        row.addWidget(self.button("", "fa5s.users", self.load_voices, True, tooltip="Refresh voices"))
        row.addWidget(self.button("Generate", "fa5s.magic", self.generate, True, primary=True, tooltip="Generate speech (Ctrl+Enter)"))
        row.addWidget(self.button("", "fa5s.user-friends", self.clone, True, tooltip="Clone voice"))
        self.cancel_btn = self.button("", "fa5s.stop-circle", self.cancel, tooltip="Cancel current job")
        self.cancel_btn.setEnabled(False); row.addWidget(self.cancel_btn)

        self.spectrum = MiniSpectrum(self)
        tools = QHBoxLayout(); tools.setSpacing(4)
        tools.addWidget(self.spectrum)
        for tip, icon, fn in [
            ("Play selection", "fa5s.play", self.play),
            ("Stop playback", "fa5s.stop", self.stop),
            ("Delete selection", "fa5s.cut", lambda: self.edit(audio.cut)),
            ("Trim to selection", "fa5s.crop", lambda: self.edit(audio.trim)),
            ("Fade in", "fa5s.signal", lambda: self.edit(audio.fade)),
            ("Fade out", "fa5s.sort-amount-down", lambda: self.edit(lambda x, a, b: audio.fade(x, a, b, True))),
            ("Add pause (0.5s)", "fa5s.pause", lambda: self.edit(lambda x, a, b: audio.silence(x, a, self.sr // 2))),
            ("Normalize audio", "fa5s.balance-scale", lambda: self.edit(lambda x, a, b: audio.normalize(x))),
            ("Undo (Ctrl+Z)", "fa5s.undo", lambda: self.swap(self.undo, self.redo)),
            ("Redo (Ctrl+Y)", "fa5s.redo", lambda: self.swap(self.redo, self.undo))]:
            tools.addWidget(self.button("", icon, fn, True, tooltip=tip))
        tools.addStretch()
        tools.addWidget(self.button("", "fa5s.folder-open", self.open_audio, True, tooltip="Open audio file"))
        tools.addWidget(self.button("", "fa5s.file-export", self.export, True, primary=True, tooltip="Export audio (Ctrl+E)"))

        top_box = QWidget()
        top_lay = QVBoxLayout(top_box); top_lay.setContentsMargins(0, 0, 0, 0); top_lay.setSpacing(8)
        top_lay.addWidget(self.text, 1); top_lay.addLayout(row); top_lay.addWidget(self.bar)

        bot_box = QWidget()
        bot_lay = QVBoxLayout(bot_box); bot_lay.setContentsMargins(0, 0, 0, 0); bot_lay.setSpacing(8)
        bot_lay.addWidget(self.plot, 1); bot_lay.addLayout(tools)

        self.vsplit = QSplitter(Qt.Orientation.Vertical)
        self.vsplit.addWidget(top_box); self.vsplit.addWidget(bot_box)
        self.vsplit.setSizes([260, 340])

        side_box = QWidget()
        side = QVBoxLayout(side_box); side.setContentsMargins(0, 0, 0, 0); side.setSpacing(6)
        side_hdr = QHBoxLayout(); side_hdr.setSpacing(4)
        side_hdr.addWidget(QLabel("History")); side_hdr.addStretch()
        side_hdr.addWidget(self.button("", "fa5s.file-import", self.load_history_item, tooltip="Load selected history item"))
        side_hdr.addWidget(self.button("", "fa5s.trash", self.delete_history_item, tooltip="Delete selected history item"))
        side_hdr.addWidget(self.button("", "fa5s.folder",
                           lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(home()))),
                           tooltip="Open Oparsen folder"))
        side.addLayout(side_hdr)
        side.addWidget(self.history)

        self.hsplit = QSplitter(Qt.Orientation.Horizontal)
        self.hsplit.addWidget(self.vsplit); self.hsplit.addWidget(side_box)
        self.hsplit.setSizes([820, 240])

        if (vs := self.settings.value("window/vsplit")):
            self.vsplit.restoreState(vs)
        if (hs := self.settings.value("window/hsplit")):
            self.hsplit.restoreState(hs)

        main = QHBoxLayout(); main.setContentsMargins(12, 12, 12, 10)
        main.addWidget(self.hsplit)
        box = QWidget(); box.setLayout(main); self.setCentralWidget(box)
        for keys, fn in [("Ctrl+Return", self.generate), ("Ctrl+Z", lambda: self.swap(self.undo, self.redo)),
                         ("Ctrl+Y", lambda: self.swap(self.redo, self.undo)), ("Ctrl+E", self.export)]:
            QShortcut(QKeySequence(keys), self, activated=lambda f=fn: self.job or f())
        self.text.textChanged.connect(self.update_estimate)
        self.text.textChanged.connect(self.update_title)
        self.speed.valueChanged.connect(self.update_estimate)
        self.voice.currentTextChanged.connect(self.update_estimate)
        if (draft := self.settings.value("draft/text", "")):
            self.text.setPlainText(draft)
        self.refresh_history(); self.statusBar().showMessage("Ready. Ctrl+Enter generates.")
        self._build_menu()

    def _build_menu(self):
        mb = self.menuBar()
        f = mb.addMenu("File")
        f.addAction(qta.icon("fa5s.file-alt", color="#e4e4e7"), "Open Project (.orps)…", self.open_script)
        f.addAction(qta.icon("fa5s.save", color="#34d399"), "Save Project (.orps)…", "Ctrl+S", self.save_script)
        f.addSeparator()
        f.addAction(qta.icon("fa5s.folder-open", color="#e4e4e7"), "Open Audio…", "Ctrl+O", self.open_audio)
        f.addAction(qta.icon("fa5s.file-export", color="#3b82f6"), "Export Audio…", "Ctrl+E", self.export)
        f.addAction(qta.icon("fa5s.folder", color="#e4e4e7"), "Open Storage Folder",
                    lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.settings.value("storage/folder", str(home())))))
        f.addSeparator()
        f.addAction(qta.icon("fa5s.sign-out-alt", color="#e4e4e7"), "Exit", "Ctrl+Q", self.close)

        e = mb.addMenu("Edit")
        e.addAction(qta.icon("fa5s.undo", color="#e4e4e7"), "Undo Audio", "Ctrl+Z", lambda: self.swap(self.undo, self.redo))
        e.addAction(qta.icon("fa5s.redo", color="#e4e4e7"), "Redo Audio", "Ctrl+Y", lambda: self.swap(self.redo, self.undo))
        e.addSeparator()
        e.addAction(qta.icon("fa5s.cut", color="#e4e4e7"), "Cut Text", self.text.cut)
        e.addAction(qta.icon("fa5s.copy", color="#e4e4e7"), "Copy Text", self.text.copy)
        e.addAction(qta.icon("fa5s.paste", color="#e4e4e7"), "Paste Text", "Ctrl+V", self.text.paste)
        e.addAction("Select All", self.text.selectAll)

        v = mb.addMenu("Voice")
        v.addAction(qta.icon("fa5s.microphone-alt", color="#34d399"), "Voice Studio & Picker…", self.open_voice_modal)
        v.addAction(qta.icon("fa5s.users", color="#e4e4e7"), "Refresh Voices", self.load_voices)
        v.addAction(qta.icon("fa5s.user-friends", color="#e4e4e7"), "Clone Voice…", self.clone)
        tags = v.addMenu(qta.icon("fa5s.tags", color="#60a5fa"), "Insert Markup Tag")
        for tag in ("[excited]", "[cheerful]", "[laugh]", "[whisper]", "[sad]", "[angry]", "[sarcastic]", "[humorous]", "[calm]", "[sigh]", "[pause 0.5s]", "[pause 1.0s]", "[normal]"):
            tags.addAction(tag, lambda checked=False, t=tag: self.text.insertPlainText(f"{t} "))

        s = mb.addMenu("Settings")
        s.addAction(qta.icon("fa5s.cog", color="#e4e4e7"), "Storage & Preferences…",
                    lambda: SetupDialog(self.settings, self, require_terms=False).exec())

        h = mb.addMenu("Help")
        h.addAction(qta.icon("fa5s.file-contract", color="#e4e4e7"), "Terms & Conditions",
                    lambda: SetupDialog(self.settings, self, require_terms=False).exec())
        h.addAction(qta.icon("fa5s.balance-scale", color="#e4e4e7"), "Legal & Licenses…", self.show_legal)
        h.addAction(qta.icon("fa5s.info-circle", color="#e4e4e7"), "About Oparsen", self.show_about)

        ai = mb.addMenu("AI")
        ai.addAction(qta.icon("fa5s.robot", color="#60a5fa"), "Copy AI Instructions", self.copy_ai_instructions)

    def button(self, label, icon, fn, lock=False, primary=False, tooltip=""):
        b = QPushButton(qta.icon(icon, color="#ffffff" if primary else "#e4e4e7"), label)
        b.setIconSize(QSize(14, 14))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if not label:
            b.setFixedSize(28, 28)
        if tooltip or label:
            b.setToolTip(tooltip or label)
        if primary: b.setObjectName("primary")
        if lock: self.busy_off.append(b)
        b.clicked.connect(lambda: fn())
        return b

    def load_history_item(self):
        item = self.history.currentItem()
        if item:
            self.text.setPlainText(item.data(Qt.ItemDataRole.UserRole))

    def delete_history_item(self, row=None):
        if row is None:
            row = self.history.currentRow()
        if row < 0: return
        self.store.delete_recent(row)
        self.refresh_history()

    def update_title(self):
        if self.current_file:
            label = Path(self.current_file).name
        else:
            lines = [ln.strip() for ln in self.text.toPlainText().splitlines() if ln.strip()]
            label = (lines[0][:36] + "…") if lines and len(lines[0]) > 36 else (lines[0] if lines else "Untitled")
        self.setWindowTitle(f"Oparsen : Windows Version 1.0.0.2026 . 90Smarter . {label}")

    def save_script(self, path=None):
        import json
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save Oparsen Project", str(home() / "project.orps"), "Oparsen Project (*.orps)")
        if not path: return
        data = {"text": self.text.toPlainText(), "voice": self.voice.currentText(), "speed": self.speed.value()}
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.current_file = path; self.update_title()
        self.statusBar().showMessage(f"Saved project {Path(path).name}")

    def open_script(self, path=None):
        import json
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open Oparsen Project", str(home()), "Oparsen Project (*.orps)")
        if not path: return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            self.current_file = path
            self.text.setPlainText(data.get("text", ""))
            if data.get("voice"): self.voice.setCurrentText(data["voice"])
            if data.get("speed"): self.speed.setValue(float(data["speed"]))
            self.update_title()
            self.statusBar().showMessage(f"Loaded project {Path(path).name}")
        except Exception as e:
            AlertDialog.show_msg(self, "Oparsen", f"Could not open project: {e}", "error")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            p = url.toLocalFile()
            if p.lower().endswith(".orps"):
                self.open_script(p)
                return

    def open_voice_modal(self):
        voices = [self.voice.itemText(i) for i in range(self.voice.count())] or ["af_heart"]
        VoiceModal(
            voices, self.kokoro, self.settings,
            on_insert=self._insert_voice_block,
            on_select=lambda name: self.voice.setCurrentText(name),
            parent=self
        ).exec()

    def _insert_voice_block(self, name, spd, text="", wrap=False):
        tag = f"[voice: {name}, speed: {spd:.1f}x]"
        if text:
            block = f"{tag}\n{text}\n[end:voice:{name}]\n" if wrap else f"{tag}\n{text}\n"
        else:
            block = f"{tag}\n"
        self.text.insertPlainText(block)

    def edit_voice_tag(self, start, end, raw_tag):
        vm = re.search(r"voice:\s*([a-z0-9_]+)", raw_tag, re.I)
        sm = re.search(r"speed:\s*([\d.]+)", raw_tag, re.I)
        pm = re.search(r"pitch:\s*([+-]?\d+)", raw_tag, re.I)
        voices = [self.voice.itemText(i) for i in range(self.voice.count())] or ["af_heart"]
        dlg = QDialog(self); dlg.setWindowTitle("Voice Tag Settings"); dlg.setFixedWidth(360)
        lay = QVBoxLayout(dlg); lay.setContentsMargins(16, 16, 16, 16); lay.setSpacing(10)
        lay.addWidget(QLabel("Voice:"))
        vcb = QComboBox()
        for v in voices: vcb.addItem(pretty_voice(v), v)
        if vm and vm.group(1) in voices:
            vcb.setCurrentIndex(voices.index(vm.group(1)))
        lay.addWidget(vcb)
        lay.addWidget(QLabel("Speed:"))
        spd = SpeedControl(float(sm.group(1)) if sm else 1.0)
        lay.addWidget(spd)
        lay.addWidget(QLabel("Pitch (semitones):"))
        pit = QSpinBox(minimum=-12, maximum=12, value=int(pm.group(1)) if pm else 0, suffix=" st")
        lay.addWidget(pit)
        btns = QHBoxLayout(); btns.addStretch()
        ok = QPushButton("Apply"); ok.setObjectName("primary"); ok.clicked.connect(dlg.accept)
        btns.addWidget(ok); lay.addLayout(btns)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            nv = vcb.currentData() or "af_heart"
            p_str = f", pitch: {pit.value():+d}st" if pit.value() else ""
            new_tag = f"[voice: {nv}, speed: {spd.value():.1f}x{p_str}]"
            c = self.text.textCursor()
            c.setPosition(start); c.setPosition(end, c.MoveMode.KeepAnchor)
            c.insertText(new_tag)

    def copy_ai_instructions(self):
        doc = (
            "You are writing a multi-voice speech script for Oparsen (Kokoro TTS).\n"
            "Follow these exact markup rules:\n\n"
            "1. VOICE BLOCKS (multi-voice & speed 0.5x–2.0x):\n"
            "   [voice: af_heart, speed: 1.0x]\n"
            "   Your spoken text here.\n"
            "   [end:voice:af_heart]\n\n"
            "   Common voices: af_heart, af_bella, af_alloy, af_nicole, am_adam, am_michael, "
            "bf_emma, bf_isabella, bm_george, bm_lewis.\n\n"
            "2. EMOTION & DELIVERY TAGS:\n"
            "   [excited], [cheerful], [laugh], [whisper], [sad], [angry], "
            "[sarcastic], [humorous], [calm], [dramatic], [normal]\n\n"
            "3. PAUSES & BREATHS:\n"
            "   [pause 0.5s], [pause 1.0s], [break 0.8s], [sigh], [gasp]\n\n"
            "4. BEST PRACTICES:\n"
            "   - Put each speaker's [voice: ...] block on its own lines.\n"
            "   - Use [pause Xs] between dramatic beats.\n"
            "   - Keep sentences natural and punctuated for clear prosody.\n"
        )
        QApplication.clipboard().setText(doc)
        self.statusBar().showMessage("AI instructions copied to clipboard.")
        AlertDialog.show_msg(self, "AI Instructions", "Oparsen AI script-writing instructions copied to clipboard!", "info")

    def show_legal(self):
        dlg = QDialog(self); dlg.setWindowTitle("Legal & Licenses"); dlg.setFixedSize(480, 340)
        lay = QVBoxLayout(dlg); lay.setContentsMargins(16, 16, 16, 16); lay.setSpacing(10)
        box = QPlainTextEdit(readOnly=True)
        box.setPlainText(
            "Oparsen — GNU General Public License v3.0 (GPL-3.0)\n\n"
            "• PyQt6 is used under GPL-3.0.\n"
            "• Kokoro ONNX & voices are subject to their respective model licenses.\n"
            "• KokoClone (optional) is subject to its repository terms.\n\n"
            "See LICENSE and THIRD_PARTY_LICENSES.md in the repository for full details."
        )
        lay.addWidget(box)
        ok = QPushButton("Close"); ok.setObjectName("primary"); ok.clicked.connect(dlg.accept)
        lay.addWidget(ok, alignment=Qt.AlignmentFlag.AlignRight)
        dlg.exec()

    def show_about(self):
        AlertDialog.show_msg(
            self, "About Oparsen",
            "Oparsen — Neural Speech & Audio Studio\n"
            "Built by Aman · 90Smarter\n\n"
            "GitHub: https://github.com/ExcelenceCodes/Opsern\n"
            "License: GPL-3.0",
            "info"
        )

    def update_estimate(self):
        raw = self.text.toPlainText()
        segs = parse_markup(raw, self.speed.value(), self.voice.currentText() or "af_heart")
        sec = sum(c if k == "pause" else (len(c.split()) / 2.5) / max(0.5, sp) for k, c, _, sp, _ in segs)
        if sec >= 60:
            self.est_label.setText(f"Est: {int(sec // 60)}m {int(sec % 60)}s")
        else:
            self.est_label.setText(f"Est: ~{sec:.1f}s")

    def notify(self, title, message, warn=False):
        if QSystemTrayIcon.isSystemTrayAvailable():
            ico = QSystemTrayIcon.MessageIcon.Warning if warn else QSystemTrayIcon.MessageIcon.Information
            self.tray.showMessage(title, message, ico, 3500)

    def run(self, fn, done):
        if self.job: return
        job = self.job = Job(fn)
        for b in self.busy_off: b.setEnabled(False)
        self.cancel_btn.setEnabled(True); self.bar.setValue(0); self.statusBar().showMessage("Working…")
        job.signals.progress.connect(self.bar.setValue)
        job.signals.done.connect(done)
        job.signals.failed.connect(lambda m: (self.notify("Oparsen Error", m, warn=True), AlertDialog.show_msg(self, "Oparsen", m, "error")))
        job.signals.finished.connect(self.finished)
        self.pool.start(job)

    def finished(self):
        self.job = None
        for b in self.busy_off: b.setEnabled(True)
        self.cancel_btn.setEnabled(False); self.statusBar().showMessage("Ready")

    def cancel(self):
        if self.job:
            self.job.stop.set(); self.statusBar().showMessage("Cancelling after the current step…")

    def load_voices(self):
        def done(names):
            self.voice.clear(); self.voice.addItems(names)
            self.voice.setCurrentText(self.store.get("voice", "af_heart"))
        self.run(self.kokoro.voices, done)

    def generate(self):
        text, voice, speed = self.text.toPlainText(), self.voice.currentText(), self.speed.value()
        def done(result):
            self.set_audio(*result); self.store.set("voice", voice)
            self.store.add(text, voice); self.refresh_history()
            self.notify("Oparsen", "Speech generation complete.")
        self.run(lambda j: self.kokoro.generate(j, text, voice, speed), done)

    def clone(self):
        if not AlertDialog.show_msg(self, "Consent", "Do you have this speaker's permission to clone their voice?", "confirm"):
            return
        ref, _ = QFileDialog.getOpenFileName(self, "Reference clip (10–30 s)", str(home() / "voices"), "Audio (*.wav *.flac *.mp3)")
        if not ref: return
        folder = self.store.get("kokoclone") or QFileDialog.getExistingDirectory(self, "KokoClone folder")
        if not folder: return
        text = self.text.toPlainText()
        def done(result):
            self.store.set("kokoclone", folder); self.set_audio(*result)
        self.run(lambda j: self.cloner.clone(j, text, "en", ref, folder), done)

    def refresh_history(self):
        self.history.clear()
        for idx, (text, voice) in enumerate(self.store.recent()):
            item = QListWidgetItem(); item.setData(Qt.ItemDataRole.UserRole, text)
            item.setSizeHint(QSize(0, 32))
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(6, 5, 6, 5); rl.setSpacing(6)
            lbl = QLabel(f"{voice}: {text[:24]}"); lbl.setStyleSheet("color:#e4e4e7;font-size:12px")
            rl.addWidget(lbl, 1)
            ld = QPushButton(qta.icon("fa5s.file-import", color="#60a5fa"), ""); ld.setFixedSize(22, 22); ld.setToolTip("Load")
            ld.clicked.connect(lambda _, t=text: self.text.setPlainText(t))
            dl = QPushButton(qta.icon("fa5s.trash", color="#ef4444"), ""); dl.setFixedSize(22, 22); dl.setToolTip("Delete")
            dl.clicked.connect(lambda _, i=idx: self.delete_history_item(i))
            rl.addWidget(ld); rl.addWidget(dl)
            item.setSizeHint(QSize(0, max(44, row.sizeHint().height() + 8)))
            self.history.addItem(item); self.history.setItemWidget(item, row)

    def set_audio(self, x, sr):
        self.x, self.sr, self.undo, self.redo = x, sr, [], []
        self.draw()

    def draw(self):
        self.plot.clear()
        curve = self.plot.plot(np.arange(len(self.x)) / self.sr, self.x, pen="#60a5fa")
        curve.setDownsampling(auto=True, method="peak"); curve.setClipToView(True)
        end = len(self.x) / self.sr
        self.region.setBounds((0, end)); self.region.setRegion((0, end))
        self.plot.addItem(self.region); self.plot.autoRange()

    def selection(self):
        a, b = (int(v * self.sr) for v in self.region.getRegion())
        return max(a, 0), min(b, len(self.x))

    def edit(self, op):
        if not len(self.x): return
        self.undo = (self.undo + [self.x])[-15:]; self.redo = []
        self.x = op(self.x, *self.selection()); self.draw()

    def swap(self, source, target):
        if source:
            target.append(self.x); self.x = source.pop(); self.draw()

    def play(self):
        try:
            import sounddevice as sd
            a, b = self.selection()
            if b > a:
                sd.play(self.x[a:b], self.sr)
                self.spectrum.set_active(True)
                QTimer.singleShot(int((b - a) / self.sr * 1000), lambda: self.spectrum.set_active(False))
        except Exception as e:
            AlertDialog.show_msg(self, "Oparsen", f"Playback failed: {e}", "error")

    def stop(self):
        try:
            import sounddevice as sd
            sd.stop()
            self.spectrum.set_active(False)
        except Exception:
            logging.exception("Stop failed")

    def open_audio(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open audio", str(home()), "Audio (*.wav *.flac *.ogg *.mp3)")
        if not path: return
        try:
            x, sr = sf.read(path, dtype="float32", always_2d=True)
            self.set_audio(x.mean(axis=1), sr)
        except Exception as e:
            AlertDialog.show_msg(self, "Oparsen", f"Could not open that file: {e}", "error")

    def export(self):
        clean = re.sub(r"\[[^\[\]]+\]", " ", self.text.toPlainText()).strip()
        first = next((ln.strip() for ln in clean.splitlines() if ln.strip()), "speech")
        safe = re.sub(r'[\\/:*?"<>|]+', "", first)[:40].strip() or "speech"
        path, _ = QFileDialog.getSaveFileName(self, "Export", str(home() / f"exports/{safe}.mp3"),
                                              "Audio (*.mp3 *.wav *.flac *.ogg *.m4a);;Oparsen Project (*.orps)")
        if not path: return
        if path.lower().endswith(".orps"):
            self.save_script(path)
            return
        x, sr = self.x, self.sr
        self.run(lambda j: audio.export(path, x, sr, -16.0, "Oparsen"),
                 lambda p: (self.statusBar().showMessage(f"Saved {p}"), self.notify("Oparsen", f"Exported to {Path(p).name}")))

    def closeEvent(self, event):
        self.settings.setValue("draft/text", self.text.toPlainText())
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/vsplit", self.vsplit.saveState())
        self.settings.setValue("window/hsplit", self.hsplit.saveState())
        self.cancel(); self.stop(); self.pool.waitForDone(); event.accept()

class SplashScreen(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setFixedSize(460, 260)
        self.setStyleSheet(
            "SplashScreen{background:#18181b;border:1px solid #2b2b33;border-radius:10px}"
            "QLabel#title{color:#ffffff;font-size:22px;font-weight:700}"
            "QLabel#sub{color:#9ca3af;font-size:12px}"
            "QLabel#status{color:#a1a1aa;font-size:12px}"
            "QLabel#pct{color:#3b82f6;font-size:12px;font-weight:600}"
        )
        lay = QVBoxLayout(self); lay.setContentsMargins(28, 28, 28, 24); lay.setSpacing(12)
        hdr = QHBoxLayout(); hdr.setSpacing(16)
        ico = QLabel()
        if ICON_PATH.exists():
            ico.setPixmap(QPixmap(str(ICON_PATH)).scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        hdr.addWidget(ico)
        titles = QVBoxLayout(); titles.setSpacing(2)
        t = QLabel("Oparsen"); t.setObjectName("title")
        s = QLabel("Neural Speech & Audio Studio"); s.setObjectName("sub")
        titles.addWidget(t); titles.addWidget(s); titles.addStretch()
        hdr.addLayout(titles, 1)
        lay.addLayout(hdr); lay.addStretch()

        info = QHBoxLayout()
        self.status = QLabel("Initializing…"); self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.pct = QLabel("0%"); self.pct.setObjectName("pct")
        info.addWidget(self.status, 1); info.addWidget(self.pct)
        lay.addLayout(info)

        self.bar = QProgressBar(textVisible=False); self.bar.setRange(0, 100); self.bar.setValue(0)
        lay.addWidget(self.bar)

    def set_progress(self, value, text=None):
        v = max(0, min(100, int(value)))
        self.bar.setValue(v); self.pct.setText(f"{v}%")
        if text: self.status.setText(text)

def main():
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(QSS)
    if ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    setup_logging()
    def crash(kind, value, tb):
        logging.critical("Unhandled", exc_info=(kind, value, tb))
        AlertDialog.show_msg(None, "Oparsen", f"Unexpected error: {value}", "error")
    sys.excepthook = crash
    if "--selftest" in sys.argv:
        audio_out, _ = Kokoro().generate(Job(None), "Self test.", "af_heart", 1.0)
        return 0 if len(audio_out) else 1
    if "--smoke" in sys.argv:
        window = Window(); window.show()
        return 0

    settings = QSettings("Oparsen", "Oparsen")
    if not settings.value("app/terms_accepted", False, type=bool):
        if SetupDialog(settings, require_terms=True).exec() != QDialog.DialogCode.Accepted:
            return 0

    splash = SplashScreen(); splash.show()
    app.processEvents()
    t0 = time.monotonic()
    pool = QThreadPool(); pool.setMaxThreadCount(1)

    kokoro_prewarm = Kokoro()

    def startup_task(job):
        job.step(10)
        models_dir = home() / "models"
        missing = not (models_dir / "kokoro-v1.0.int8.onnx").exists() or not (models_dir / "voices-v1.0.bin").exists()
        if missing:
            download(job)
        else:
            job.step(55)
        kokoro_prewarm.load(job)
        job.step(100)
        return True

    job = Job(startup_task)
    def on_progress(v):
        msg = "Downloading Kokoro ONNX models…" if v < 55 else ("Warming up neural speech engine…" if v < 95 else "Starting workspace…")
        splash.set_progress(v, msg)
    job.signals.progress.connect(on_progress)

    window_holder = {}
    def launch():
        w = Window()
        w.kokoro = kokoro_prewarm
        window_holder["w"] = w
        w.show()
        w.load_voices()
        splash.close()
    def finish_launch():
        elapsed = time.monotonic() - t0
        delay = max(250, int((4.0 - elapsed) * 1000))
        QTimer.singleShot(delay, launch)

    job.signals.done.connect(lambda _: finish_launch())
    job.signals.failed.connect(lambda m: (splash.set_progress(100, f"Ready ({m[:36]}…)" if len(m) > 36 else f"Ready ({m})"), finish_launch()))
    pool.start(job)
    return app.exec()

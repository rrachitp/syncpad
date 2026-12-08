"""History: replay a note's changes with a slider (time travel) and restore an old version."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QListWidget, QListWidgetItem, QPlainTextEdit, QSlider, QWidget

from ..kit.theme import ThemeManager
from ..kit.widgets import Card, PageHeader, button, label, page_layout


def describe(c) -> str:
    t = c.body.get("t")
    if t == "note":
        return "created the note"
    if t == "set":
        return f"set {c.body['k']} = {str(c.body.get('v'))[:40]!r}"
    if t == "ins":
        s = c.body["s"].replace("\n", "⏎")
        return f"typed {len(c.body['s'])} char(s): “{s[:40]}{'…' if len(s) > 40 else ''}”"
    if t == "del":
        return f"deleted {len(c.body['ids'])} char(s)"
    return t or "?"


class HistoryPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        lay = page_layout(self)
        lay.addWidget(PageHeader("History", "Every change is kept, so any note can be replayed to any point in time. "
                                            "Colours show which device made each change."))
        self.note = QComboBox()
        self.slider = QSlider(Qt.Horizontal)
        self.position = label("", "muted")
        self.restore_btn = button("Restore this version", "tonal", "history")
        top = Card()
        r = QHBoxLayout()
        r.addWidget(label("Note"))
        r.addWidget(self.note, 1)
        r.addWidget(self.restore_btn)
        top.add(r)
        r2 = QHBoxLayout()
        r2.addWidget(self.slider, 1)
        r2.addWidget(self.position)
        top.add(r2)
        lay.addWidget(top)
        body = QHBoxLayout()
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.changes = QListWidget()
        left = Card()
        left.add(label("Text at this point", "title"))
        left.add(self.text, 1)
        right = Card()
        right.add(label("Changes", "title"))
        right.add(self.changes, 1)
        right.setMaximumWidth(520)
        body.addWidget(left, 3)
        body.addWidget(right, 2)
        lay.addLayout(body, 1)
        self.note.currentIndexChanged.connect(self._load_note)
        self.slider.valueChanged.connect(self._show)
        self.changes.currentRowChanged.connect(lambda row: self.slider.setValue(row + 1) if row >= 0 else None)
        self.restore_btn.clicked.connect(self._restore)
        self._history = []

    def refresh(self):
        ws = self.win.session.ws
        current = self.note.currentData()
        self.note.blockSignals(True)
        self.note.clear()
        for n in ws.visible_notes(include_trashed=True):
            self.note.addItem(("🗑 " if n.trashed else "") + n.title, n.id)
        idx = self.note.findData(current)
        self.note.setCurrentIndex(max(0, idx))
        self.note.blockSignals(False)
        self._load_note()

    def _load_note(self):
        nid = self.note.currentData()
        ws = self.win.session.ws
        self._history = ws.note_history(nid) if nid else []
        devices = sorted({c.replica for c in self._history})
        s = ThemeManager.instance().scheme
        palette = s.series or [s.primary, s.tertiary, s.warning, s.success]
        self.changes.blockSignals(True)
        self.changes.clear()
        for c in self._history:
            who = ws.name if c.replica == ws.replica else ws.names.get(c.replica, f"device {c.replica}")
            item = QListWidgetItem(f"{time.strftime('%d %b %H:%M:%S', time.localtime(c.at))} · {who}\n{describe(c)}")
            item.setForeground(QColor(palette[devices.index(c.replica) % len(palette)]))
            self.changes.addItem(item)
        self.changes.blockSignals(False)
        self.slider.blockSignals(True)
        self.slider.setRange(0, len(self._history))
        self.slider.setValue(len(self._history))
        self.slider.blockSignals(False)
        self._show(len(self._history))

    def _show(self, upto: int):
        nid = self.note.currentData()
        if not nid:
            self.text.clear()
            self.position.setText("")
            return
        self.text.setPlainText(self.win.session.ws.text_at(nid, upto))
        self.position.setText(f"change {upto:,} of {len(self._history):,}")
        self.changes.blockSignals(True)
        self.changes.setCurrentRow(upto - 1)
        self.changes.blockSignals(False)

    def _restore(self):
        nid = self.note.currentData()
        if not nid:
            return
        self.win.session.ws.set_text(nid, self.text.toPlainText())
        self.win.toast("Version restored as a new change (it syncs like any edit)", "success")
        self._load_note()

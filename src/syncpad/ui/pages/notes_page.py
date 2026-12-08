"""Notes: a searchable list and a Markdown editor kept in sync with the CRDT."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QSplitter, QTextBrowser, QWidget,
)

from ...core.rga import diff_edit
from ..kit.widgets import Card, EmptyState, SegmentedControl, button, label

COLORS = {"": "None", "#2563EB": "Blue", "#16A34A": "Green", "#D97706": "Amber", "#DC2626": "Red", "#7C3AED": "Violet"}


def ago(t: float) -> str:
    d = max(0, time.time() - t)
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    return time.strftime("%d %b", time.localtime(t))


class NotesPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        self.current: str | None = None
        self._applying = False
        self._shown_text = ""
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(300)
        self.debounce.timeout.connect(self.flush)

        # ---- list ----
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search notes…")
        self.search.setClearButtonEnabled(True)
        self.filter = SegmentedControl([("all", "All"), ("pinned", "Pinned"), ("trash", "Trash")], "all")
        self.new_btn = button("New note", "filled", "add")
        self.list = QListWidget()
        self.list.setSpacing(2)
        left = Card(padding=14)
        left.add(self.new_btn)
        left.add(self.search)
        left.add(self.filter)
        left.add(self.list, 1)
        left.setMinimumWidth(270)
        left.setMaximumWidth(360)

        # ---- editor ----
        self.title = QLineEdit()
        self.title.setPlaceholderText("Title (optional: the first line is used otherwise)")
        f = self.title.font()
        f.setPointSizeF(15)
        f.setBold(True)
        self.title.setFont(f)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("tags, comma separated")
        self.pin = button("Pin", "outlined", "sparkle")
        self.pin.setCheckable(True)
        self.trash = button("Move to trash", "text", "delete")
        self.mode = SegmentedControl([("edit", "Edit"), ("split", "Split"), ("preview", "Preview")], "split")
        self.editor = QPlainTextEdit()
        mono = QFont("Cascadia Mono")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSizeF(10.5)
        self.editor.setFont(mono)
        self.editor.setPlaceholderText("Write in Markdown…")
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.editor)
        self.split.addWidget(self.preview)
        self.status = label("", "caption")
        right = Card(padding=18)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.pin)
        top.addWidget(self.trash)
        right.add(top)
        row = QHBoxLayout()
        row.addWidget(self.tags, 1)
        row.addWidget(self.mode)
        right.add(row)
        right.add(self.split, 1)
        right.add(self.status)
        self.empty = EmptyState("document", "No note selected", "Create a note or pick one from the list.")
        self.editor_box = right

        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(16)
        lay.addWidget(left)
        lay.addWidget(right, 1)
        lay.addWidget(self.empty, 1)

        self.new_btn.clicked.connect(self.new_note)
        self.search.textChanged.connect(self.refresh_list)
        self.filter.changed.connect(lambda _k: self.refresh_list())
        self.list.currentItemChanged.connect(self._select_item)
        self.editor.textChanged.connect(self._typed)
        self.title.editingFinished.connect(lambda: self._set_meta("title", self.title.text().strip()))
        self.tags.editingFinished.connect(self._save_tags)
        self.pin.toggled.connect(lambda on: self._set_meta("pinned", bool(on)))
        self.trash.clicked.connect(self._toggle_trash)
        self.mode.changed.connect(self._apply_mode)
        self._apply_mode("split")
        self.refresh_list()
        self._show_editor(False)

    # ---- helpers --------------------------------------------------------------------------
    @property
    def ws(self):
        return self.win.session.ws

    def _show_editor(self, on: bool):
        self.editor_box.setVisible(on)
        self.empty.setVisible(not on)

    def _apply_mode(self, key: str):
        self.editor.setVisible(key in ("edit", "split"))
        self.preview.setVisible(key in ("preview", "split"))

    def refresh_list(self):
        query = self.search.text().strip().lower()
        mode = self.filter.current if hasattr(self.filter, "current") else "all"
        notes = self.ws.visible_notes(include_trashed=True)
        self.list.blockSignals(True)
        self.list.clear()
        select_row = -1
        for n in notes:
            if mode == "trash" and not n.trashed:
                continue
            if mode != "trash" and n.trashed:
                continue
            if mode == "pinned" and not n.get("pinned", False):
                continue
            body = n.text.text()
            if query and query not in body.lower() and query not in n.title.lower() and query not in str(n.get("tags", "")).lower():
                continue
            pin = "★ " if n.get("pinned", False) else ""
            item = QListWidgetItem(f"{pin}{n.title}\n{ago(n.updated_at)} · {len(body):,} chars · {len(n.authors)} device(s)")
            item.setData(Qt.UserRole, n.id)
            item.setToolTip(", ".join(sorted(t for t in str(n.get("tags", "")).split(",") if t.strip())))
            self.list.addItem(item)
            if n.id == self.current:
                select_row = self.list.count() - 1
        if select_row >= 0:
            self.list.setCurrentRow(select_row)
        self.list.blockSignals(False)

    def new_note(self):
        self.flush()
        nid = self.ws.create_note()
        self.filter.set_current("all", emit=False)
        self.current = nid
        self.refresh_list()
        self.open_note(nid)
        self.editor.setFocus()

    def _select_item(self, item, _prev=None):
        if item is None:
            return
        self.flush()
        self.open_note(item.data(Qt.UserRole))

    def open_note(self, nid: str):
        note = self.ws.notes.get(nid)
        if note is None:
            self._show_editor(False)
            return
        self.current = nid
        self._show_editor(True)
        self._applying = True
        self.title.setText(str(note.get("title", "") or ""))
        self.tags.setText(str(note.get("tags", "") or ""))
        self.pin.setChecked(bool(note.get("pinned", False)))
        self.trash.setText("Restore" if note.trashed else "Move to trash")
        self._shown_text = note.text.text()
        self.editor.setPlainText(self._shown_text)
        self.preview.setMarkdown(self._shown_text)
        self._applying = False
        self._update_status()

    def _update_status(self):
        if not self.current or self.current not in self.ws.notes:
            return
        note = self.ws.notes[self.current]
        hist = len(self.ws.note_history(self.current))
        self.status.setText(f"{len(note.text):,} characters · {hist:,} changes from {len(note.authors)} device(s) · "
                            f"edited {ago(note.updated_at)} · {note.text.tombstones():,} tombstones")

    # ---- local edits -------------------------------------------------------------------------
    def _typed(self):
        if self._applying or not self.current:
            return
        self.debounce.start()

    def flush(self):
        """Turns the editor's pending changes into CRDT changes (one insert run per burst of typing)."""
        self.debounce.stop()
        if not self.current or self.current not in self.ws.notes:
            return
        text = self.editor.toPlainText()
        if text != self._shown_text:
            self.ws.set_text(self.current, text)
            self._shown_text = text
            self.preview.setMarkdown(text)
            self._update_status()

    def _set_meta(self, key: str, value):
        if self._applying or not self.current:
            return
        if self.ws.notes[self.current].get(key, None if key == "title" else False) == value:
            return
        self.ws.set_meta(self.current, key, value)
        self.refresh_list()

    def _save_tags(self):
        tags = ", ".join(t.strip() for t in self.tags.text().split(",") if t.strip())
        self._set_meta("tags", tags)

    def _toggle_trash(self):
        if not self.current:
            return
        self.flush()
        note = self.ws.notes[self.current]
        self.ws.set_meta(self.current, "trashed", not note.trashed)
        self.win.toast("Moved to trash" if not note.trashed else "Restored", "info")
        self.trash.setText("Restore" if self.ws.notes[self.current].trashed else "Move to trash")
        self.refresh_list()

    # ---- remote edits -------------------------------------------------------------------------
    def on_changes(self, changes, remote: bool):
        if remote:
            touched = {c.note for c in changes}
            if self.current in touched:
                self.flush()  # keep local typing before merging remote text
                self._merge_remote()
        self.refresh_list()
        self._update_status()

    def _merge_remote(self):
        note = self.ws.notes[self.current]
        new = note.text.text()
        current = self.editor.toPlainText()
        if new == current:
            return
        pos, deleted, inserted = diff_edit(current, new)
        self._applying = True
        cursor = QTextCursor(self.editor.document())
        cursor.setPosition(pos)
        cursor.setPosition(pos + deleted, QTextCursor.KeepAnchor)
        cursor.insertText(inserted)  # other cursors (the user's) move with the edit
        self._shown_text = new
        self.preview.setMarkdown(new)
        meta = note
        if not self.title.hasFocus():
            self.title.setText(str(meta.get("title", "") or ""))
        self._applying = False

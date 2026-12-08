"""Settings: appearance, storage location and about."""
from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ... import __version__
from ..kit.appearance import AppearanceCard
from ..kit.widgets import Card, PageHeader, button, label, page_layout, scroll_page


class SettingsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        inner = QWidget()
        lay = page_layout(inner)
        lay.addWidget(PageHeader("Settings"))
        lay.addWidget(AppearanceCard())
        data = Card()
        data.add(label("Data", "title"))
        self.where = label("", "muted", wrap=True)
        data.add(self.where)
        open_btn = button("Open data folder", "outlined", "folder")
        export_btn = button("Export notes as Markdown…", "outlined", "download")
        data.add(open_btn)
        data.add(export_btn)
        lay.addWidget(data)
        about = Card()
        about.add(label("About", "title"))
        about.add(label(f"syncpad {__version__} · local-first notes with CRDTs written from scratch · MIT © rrachitp\n"
                        "Shortcuts: Ctrl+N new note · Ctrl+F search · Ctrl+1–5 pages · Ctrl+T light/dark", "muted", wrap=True))
        lay.addWidget(about)
        lay.addStretch(1)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scroll_page(inner))
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.win.data_dir))))
        export_btn.clicked.connect(self.win.export_markdown)
        self.refresh()

    def refresh(self):
        s = self.win.session
        self.where.setText(f"Workspace file: {s.store.path} ({s.store.size_bytes() / 1024:,.0f} KiB)")

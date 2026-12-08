"""syncpad desktop application."""
from __future__ import annotations

import re
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QFileDialog

from ..core.session import Session
from .bridge import Bridge
from .kit.shell import AppShell, create_app
from .pages.history_page import HistoryPage
from .pages.lab_page import LabPage
from .pages.notes_page import NotesPage
from .pages.settings_page import SettingsPage
from .pages.sync_page import SyncPage


def default_data_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or str(Path.home() / ".syncpad")
    return Path(base) / "workspaces"


class MainWindow(AppShell):
    def __init__(self, data_dir: Path | None = None, settings: QSettings | None = None, start_sync: bool = True):
        super().__init__("syncpad", "sync\npad", "S")
        self.settings = settings or QSettings("rrachitp", "syncpad")
        self.data_dir = Path(data_dir or default_data_dir())
        self.bridge = Bridge()
        self.session = self._open_session(self.settings.value("workspace/code", None))
        self.notes = NotesPage(self)
        self.sync = SyncPage(self)
        self.history = HistoryPage(self)
        self.lab = LabPage(self)
        self.settings_page = SettingsPage(self)
        self.add_page("notes", "document", "Notes", self.notes)
        self.add_page("sync", "network", "Sync", self.sync)
        self.add_page("history", "history", "History", self.history)
        self.add_page("lab", "flask", "Lab", self.lab)
        self.add_page("settings", "settings", "Settings", self.settings_page, bottom=True)
        self.bridge.changed.connect(self._on_changes, Qt.QueuedConnection)
        self.bridge.event.connect(self.sync.log_event, Qt.QueuedConnection)
        self.stack.currentChanged.connect(self._page_changed)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=lambda: (self.go("notes"), self.notes.new_note()))
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.go("notes"), self.notes.search.setFocus()))
        notes = self.session.ws.visible_notes()
        if notes:
            self.notes.current = notes[0].id
            self.notes.refresh_list()
            self.notes.open_note(notes[0].id)
        if start_sync:
            self.sync.restore(self.settings.value("sync/lan", "true") == "true", int(self.settings.value("sync/port", 0)),
                              str(self.settings.value("sync/folder", "")), self.settings.value("sync/folder_on", "false") == "true")

    def _open_session(self, code) -> Session:
        session = Session(self.data_dir, code, on_event=lambda kind, text: self.bridge.event.emit(kind, text))
        self.settings.setValue("workspace/code", session.code)
        session.ws.subscribe(lambda changes, remote: self.bridge.changed.emit(changes, remote))
        return session

    def save_sync_settings(self):
        self.settings.setValue("sync/lan", "true" if self.sync.lan_on.isChecked() else "false")
        self.settings.setValue("sync/port", self.sync.port.value())
        self.settings.setValue("sync/folder", self.sync.folder_path.text())
        self.settings.setValue("sync/folder_on", "true" if self.sync.folder_on.isChecked() else "false")

    def switch_workspace(self, code: str):
        self.notes.flush()
        lan, folder_on = self.sync.lan_on.isChecked(), self.sync.folder_on.isChecked()
        self.session.close()
        self.session = self._open_session(code)
        self.sync.code.setText(self.session.code)
        self.notes.current = None
        self.notes.refresh_list()
        self.notes._show_editor(False)
        self.sync.lan_on.setChecked(False)
        self.sync.folder_on.setChecked(False)
        self.sync.restore(lan, self.sync.port.value(), self.sync.folder_path.text(), folder_on)
        self.toast("Joined the workspace. Notes appear as devices connect.", "success", 5000)

    def _on_changes(self, changes, remote):
        self.notes.on_changes(changes, remote)
        if self.stack.currentWidget() is self.history and remote:
            self.history.refresh()

    def _page_changed(self, _i):
        self.notes.flush()
        w = self.stack.currentWidget()
        if w is self.history:
            self.history.refresh()
        elif w is self.settings_page:
            self.settings_page.refresh()

    def export_markdown(self):
        folder = QFileDialog.getExistingDirectory(self, "Export notes to")
        if not folder:
            return
        n = export_notes(self.session, folder)
        self.toast(f"Exported {n} note(s)", "success")

    def closeEvent(self, e):
        self.notes.flush()
        self.save_sync_settings()
        self.session.close()
        super().closeEvent(e)


def export_notes(session: Session, folder: str) -> int:
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    count = 0
    for n in session.ws.visible_notes():
        name = re.sub(r"[^\w\- ]+", "", n.title).strip() or n.id
        (out / f"{name[:60]}.md").write_text(n.text.text(), encoding="utf-8")
        count += 1
    return count


def main() -> int:
    app, _ = create_app("rrachitp", "syncpad")
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

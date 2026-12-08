"""Sync: workspace code, devices on the network, shared-folder sync and an activity log."""
from __future__ import annotations

import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLineEdit, QListWidget, QSpinBox,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ...core.crypto import normalize_code
from ..kit.widgets import Card, PageHeader, StatCard, button, label, page_layout, scroll_page


class SyncPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        inner = QWidget()
        lay = page_layout(inner)
        header = PageHeader("Sync", "Your notes work offline. Devices that share the workspace code merge their changes "
                                    "automatically, with no server and no conflicts to resolve.")
        lay.addWidget(header)

        stats = QHBoxLayout()
        self.s_devices = StatCard("Devices connected", "0", "network")
        self.s_changes = StatCard("Changes in this workspace", "0", "history")
        self.s_replicas = StatCard("Devices that ever edited", "0", "globe")
        self.s_pending = StatCard("Waiting for dependencies", "0", "clock")
        for s in (self.s_devices, self.s_changes, self.s_replicas, self.s_pending):
            stats.addWidget(s)
        lay.addLayout(stats)

        ws_card = Card()
        ws_card.add(label("Workspace", "title"))
        self.device = QLineEdit()
        self.code = QLineEdit()
        self.code.setReadOnly(True)
        copy = button("Copy code", "tonal", "copy")
        join = button("Join workspace…", "outlined", "link")
        grid = QGridLayout()
        grid.addWidget(label("This device's name"), 0, 0)
        grid.addWidget(self.device, 0, 1)
        grid.addWidget(label("Workspace code"), 1, 0)
        row = QHBoxLayout()
        row.addWidget(self.code, 1)
        row.addWidget(copy)
        row.addWidget(join)
        grid.addLayout(row, 1, 1)
        ws_card.add(grid)
        ws_card.add(label("Anyone with the code can read and edit these notes. Changes are encrypted with "
                          "ChaCha20-Poly1305 using a key derived from the code (scrypt).", "caption", wrap=True))
        lay.addWidget(ws_card)

        lan = Card()
        lan.add(label("Local network", "title"))
        self.lan_on = QCheckBox("Sync with devices on this network (finds them automatically)")
        self.port = QSpinBox()
        self.port.setRange(0, 65535)
        self.port.setSpecialValueText("automatic")
        self.manual = QLineEdit()
        self.manual.setPlaceholderText("192.168.1.20:47900")
        connect_btn = button("Connect", "outlined", "network")
        r2 = QHBoxLayout()
        r2.addWidget(label("Listen on port"))
        r2.addWidget(self.port)
        r2.addSpacing(18)
        r2.addWidget(label("Or connect to"))
        r2.addWidget(self.manual, 1)
        r2.addWidget(connect_btn)
        lan.add(self.lan_on)
        lan.add(r2)
        self.lan_status = label("", "caption", wrap=True)
        lan.add(self.lan_status)
        self.peers = QTableWidget(0, 5)
        self.peers.setHorizontalHeaderLabels(["Device", "Address", "Sent", "Received", "Connected"])
        self.peers.verticalHeader().hide()
        self.peers.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.peers.setMinimumHeight(150)
        lan.add(self.peers)
        lay.addWidget(lan)

        folder = Card()
        folder.add(label("Shared folder", "title"))
        self.folder_on = QCheckBox("Also sync through a folder (OneDrive, Dropbox, Google Drive, network share)")
        self.folder_path = QLineEdit()
        self.folder_path.setReadOnly(True)
        pick = button("Choose…", "outlined", "folder")
        r3 = QHBoxLayout()
        r3.addWidget(self.folder_path, 1)
        r3.addWidget(pick)
        folder.add(self.folder_on)
        folder.add(r3)
        folder.add(label("Each device appends encrypted changes to its own file, so the cloud client never sees a "
                         "conflicting edit.", "caption", wrap=True))
        lay.addWidget(folder)

        log = Card()
        log.add(label("Activity", "title"))
        self.log = QListWidget()
        self.log.setMinimumHeight(160)
        log.add(self.log)
        lay.addWidget(log)
        lay.addStretch(1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(inner))

        s = window.session
        self.device.setText(s.ws.name)
        self.code.setText(s.code)
        self.device.editingFinished.connect(lambda: self.win.session.set_device_name(self.device.text().strip() or "This device"))
        copy.clicked.connect(self._copy)
        join.clicked.connect(self._join)
        self.lan_on.toggled.connect(self._toggle_lan)
        connect_btn.clicked.connect(self._connect)
        pick.clicked.connect(self._pick_folder)
        self.folder_on.toggled.connect(self._toggle_folder)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1500)
        self.refresh()

    def restore(self, lan: bool, port: int, folder: str, folder_on: bool):
        self.port.setValue(port)
        self.folder_path.setText(folder)
        self.lan_on.setChecked(lan)
        self.folder_on.setChecked(folder_on and bool(folder))

    def log_event(self, kind: str, text: str):
        self.log.insertItem(0, f"{time.strftime('%H:%M:%S')}  {text}")
        while self.log.count() > 200:
            self.log.takeItem(self.log.count() - 1)

    def refresh(self):
        s = self.win.session
        st = s.ws.stats()
        peers = s.node.peer_list() if s.node else []
        self.s_devices.set(str(len(peers)), "LAN" if s.node else "LAN sync off")
        self.s_changes.set(f"{st['changes']:,}")
        self.s_replicas.set(str(st["replicas"]))
        self.s_pending.set(str(st["pending"]))
        self.peers.setRowCount(len(peers))
        for i, p in enumerate(peers):
            for j, v in enumerate([p.name, p.address, f"{p.sent:,}", f"{p.received:,}", time.strftime("%H:%M:%S", time.localtime(p.connected_at))]):
                self.peers.setItem(i, j, QTableWidgetItem(v))
        if s.node:
            self.lan_status.setText(f"Listening on port {s.node.port}. Allow syncpad through Windows Firewall when asked.")
        else:
            self.lan_status.setText("Off.")

    def _copy(self):
        QGuiApplication.clipboard().setText(self.code.text())
        self.win.toast("Workspace code copied", "success")

    def _join(self):
        code, ok = QInputDialog.getText(self, "Join workspace", "Workspace code (16 characters):")
        if not ok or not code.strip():
            return
        try:
            normalize_code(code)
        except ValueError as e:
            self.win.toast(str(e), "error")
            return
        self.win.switch_workspace(code.strip())

    def _toggle_lan(self, on: bool):
        s = self.win.session
        if on:
            try:
                port = s.start_lan(self.port.value())
                self.win.toast(f"LAN sync on (port {port})", "success")
            except OSError as e:
                self.win.toast(f"Could not start LAN sync: {e}", "error")
                self.lan_on.setChecked(False)
        else:
            s.stop_lan()
        self.win.save_sync_settings()
        self.refresh()

    def _connect(self):
        s = self.win.session
        text = self.manual.text().strip()
        if not s.node:
            self.lan_on.setChecked(True)
        if ":" not in text or s.node is None:
            self.win.toast("Enter an address like 192.168.1.20:47900", "warning")
            return
        host, port = text.rsplit(":", 1)
        try:
            s.node.connect(host, int(port))
        except (OSError, ValueError) as e:
            self.win.toast(f"Could not connect: {e}", "error")

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Shared folder")
        if d:
            self.folder_path.setText(d)
            if self.folder_on.isChecked():
                self._toggle_folder(True)
            else:
                self.folder_on.setChecked(True)

    def _toggle_folder(self, on: bool):
        s = self.win.session
        if on:
            if not self.folder_path.text():
                self._pick_folder()
                return
            try:
                s.start_folder(self.folder_path.text())
            except OSError as e:
                self.win.toast(f"Folder sync failed: {e}", "error")
                self.folder_on.setChecked(False)
        else:
            s.stop_folder()
        self.win.save_sync_settings()

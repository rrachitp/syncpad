"""Everything a running syncpad needs: the workspace, its store and the sync transports."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .crypto import Channel, new_workspace_code
from .folder import FolderSync
from .net import SyncNode
from .store import Store
from .workspace import Workspace

WELCOME = """# Welcome to syncpad

Notes here are **local-first**: they live on this device and work offline. Every edit becomes a small
change in a CRDT, so devices can edit the same note at the same time and still end up with identical text.

To sync another PC:
1. Install syncpad there and open **Sync**.
2. Choose **Join workspace** and type this workspace's code.
3. Keep both on the same network, or pick the same shared folder (OneDrive, Dropbox, a USB stick).

Changes are encrypted with a key derived from the code before they leave the device.
"""


class Session:
    def __init__(self, data_dir: str | Path, code: str | None = None, device_name: str = "This device",
                 on_event: Callable[[str, str], None] | None = None):
        self.data_dir = Path(data_dir)
        self.code = code or new_workspace_code()
        self.channel = Channel(self.code)
        self.store = Store(self.data_dir / f"{self.channel.tag}.db")
        self.ws: Workspace = self.store.load(device_name)
        self.store.attach(self.ws)
        self.on_event = on_event or (lambda kind, text: None)
        self.node: SyncNode | None = None
        self.folder: FolderSync | None = None
        if not self.ws.notes and self.store.get("welcomed") is None and code is None:
            self.ws.create_note(WELCOME)
            self.store.put("welcomed", "1")

    def set_device_name(self, name: str) -> None:
        self.ws.name = name
        self.store.put("device_name", name)

    def start_lan(self, port: int = 0, discovery: bool = True) -> int:
        self.stop_lan()
        self.node = SyncNode(self.ws, self.channel, port=port, discovery=discovery, on_event=self.on_event)
        return self.node.start()

    def stop_lan(self) -> None:
        if self.node is not None:
            self.node.stop()
            self.node = None

    def start_folder(self, folder: str, interval: float = 2.0) -> None:
        self.stop_folder()
        self.folder = FolderSync(self.ws, self.channel, folder)
        self.folder.start(interval)
        self.store.put("folder", folder)
        self.on_event("info", f"Syncing through {folder}")

    def stop_folder(self) -> None:
        if self.folder is not None:
            self.folder.stop()
            self.folder = None

    def close(self) -> None:
        self.stop_lan()
        self.stop_folder()
        self.store.save_snapshot(self.ws)
        self.store.close()

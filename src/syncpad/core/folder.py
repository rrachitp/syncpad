"""Sync through any shared folder (OneDrive, Dropbox, Google Drive, a USB stick, a network share).

Each device appends its changes, sealed with the workspace key, to its own file
``syncpad-<tag>/<replica>.log``. Devices never write to each other's files, so the cloud client never sees
a conflict. Every device reads the other files from where it last stopped and relays changes it learned
elsewhere (for example over the LAN), so the folder works as a hub.
"""
from __future__ import annotations

import threading
from pathlib import Path

from .crypto import AuthError, Channel
from .workspace import Change, Workspace


class FolderSync:
    def __init__(self, ws: Workspace, channel: Channel, folder: str | Path):
        self.ws = ws
        self.channel = channel
        self.dir = Path(folder) / f"syncpad-{channel.tag}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.own = self.dir / f"{ws.replica}.log"
        self._offsets: dict[str, int] = {}
        self._folder_vv: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.errors = 0
        self._read_file(self.own)  # what this device already wrote

    def _note(self, changes: list[Change]) -> None:
        for c in changes:
            if c.seq > self._folder_vv.get(c.replica, 0):
                self._folder_vv[c.replica] = c.seq

    def _read_file(self, path: Path) -> list[Change]:
        start = self._offsets.get(path.name, 0)
        try:
            with open(path, "rb") as f:
                f.seek(start)
                data = f.read()
        except FileNotFoundError:
            return []
        end = data.rfind(b"\n")
        if end < 0:
            return []  # a partial line is still being written
        self._offsets[path.name] = start + end + 1
        out: list[Change] = []
        for line in data[: end + 1].splitlines():
            if not line.strip():
                continue
            try:
                out.extend(Change.from_json(d) for d in self.channel.open_text(line.decode()))
            except (AuthError, ValueError, KeyError):
                self.errors += 1
        self._note(out)
        return out

    def sync_once(self) -> tuple[int, int]:
        """Reads everything new from the other devices, then appends what the folder is missing.
        Returns (changes received, changes written)."""
        incoming: list[Change] = []
        for path in sorted(self.dir.glob("*.log")):
            if path != self.own:
                incoming.extend(self._read_file(path))
        applied = self.ws.receive(incoming)
        missing = self.ws.changes_since(self._folder_vv)
        if missing:
            line = self.channel.seal_text([c.to_json() for c in missing]) + "\n"
            with open(self.own, "a", encoding="ascii") as f:
                f.write(line)
                f.flush()
            self._offsets[self.own.name] = self.own.stat().st_size
            self._note(missing)
        return len(applied), len(missing)

    def start(self, interval: float = 2.0) -> None:
        def loop():
            while not self._stop.is_set():
                try:
                    self.sync_once()
                except OSError:
                    self.errors += 1
                self._stop.wait(interval)

        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

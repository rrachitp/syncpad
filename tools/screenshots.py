"""Renders the README screenshots with two real devices syncing over localhost.
Run: python tools/screenshots.py docs/screenshots"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QSettings  # noqa: E402

from syncpad.core.session import Session  # noqa: E402
from syncpad.ui.app import MainWindow  # noqa: E402
from syncpad.ui.kit.shell import create_app  # noqa: E402

PLAN = """# Trip to Goa — packing list

- [x] Tickets (Mumbai → Madgaon, 7:10 am)
- [ ] Sunscreen and a hat
- [ ] Charger for the camera
- [ ] **Book** the homestay near Palolem

## Budget
| Item | Cost |
|---|---|
| Train | ₹1,850 |
| Stay (3 nights) | ₹7,500 |
"""


def pump(app, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def main(out: str) -> None:
    Path(out).mkdir(parents=True, exist_ok=True)
    app, tm = create_app("rrachitp", "syncpad-shots")
    tmp = Path(tempfile.mkdtemp())
    settings = QSettings(str(tmp / "s.ini"), QSettings.IniFormat)
    w = MainWindow(data_dir=tmp / "a", settings=settings, start_sync=False)
    w.session.set_device_name("Desktop")
    w.sync.device.setText("Desktop")
    w.resize(1360, 860)
    w.show()
    ws = w.session.ws
    trip = ws.create_note(PLAN, title="Goa trip")
    ws.set_meta(trip, "pinned", True)
    ws.set_meta(trip, "tags", "travel, family")
    ws.create_note("# Reading list\n\n1. Designing Data-Intensive Applications\n2. Crafting Interpreters\n3. The Art of Doing Science and Engineering\n",
                   title="Reading list")
    ws.create_note("# Ideas\n\n- syncpad: add a Fugue sequence CRDT and compare interleaving\n- tinyquery: window functions\n")
    # A second device in the same workspace, connected over TCP.
    laptop = Session(tmp / "b", w.session.code, device_name="Laptop")
    port = w.session.start_lan(0, discovery=False)
    w.sync.lan_on.blockSignals(True)
    w.sync.lan_on.setChecked(True)
    w.sync.lan_on.blockSignals(False)
    laptop.start_lan(0, discovery=False)
    laptop.node.connect("127.0.0.1", port)
    end = time.time() + 5
    while trip not in laptop.ws.notes and time.time() < end:
        pump(app, 0.05)
    lw = laptop.ws
    note = lw.notes[trip]
    pos = note.text.text().index("- [ ] Charger")
    lw.edit(trip, pos, 0, "- [ ] Swimsuits (added on the laptop)\n")
    lw.set_text(trip, lw.notes[trip].text.text().replace("- [ ] Sunscreen", "- [x] Sunscreen"))
    pump(app, 0.8)
    w.notes.current = trip
    w.notes.refresh_list()
    w.notes.open_note(trip)
    w.lab.ops.setValue(2000)
    w.lab.run(synchronous=True)
    pump(app, 3.6)  # let the toast fade
    w.sync.refresh()
    for mode in ("light", "dark"):
        tm.set_mode(mode)
        if mode == "dark":
            tm.set_accent("#0D9488")
        pump(app, 0.3)
        for page in ("notes", "sync", "history", "lab"):
            w.go(page)
            pump(app, 0.4)
            w.grab().save(str(Path(out) / f"{page}-{mode}.png"))
    laptop.close()
    w.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots")

"""Moves workspace and network callbacks (from any thread) onto the Qt event loop."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class Bridge(QObject):
    changed = Signal(object, bool)  # (list[Change], remote)
    event = Signal(str, str)        # (kind, text)

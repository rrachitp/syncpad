import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402

from syncpad.core.workspace import Change  # noqa: E402
from syncpad.ui.app import MainWindow  # noqa: E402
from syncpad.ui.kit.shell import create_app  # noqa: E402


def test_window_edits_merge_and_pages(tmp_path):
    app, _ = create_app("rrachitp", "syncpad-tests")
    w = MainWindow(data_dir=tmp_path, settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), start_sync=False)
    w.show()
    app.processEvents()
    w.notes.new_note()
    w.notes.editor.setPlainText("typed locally")
    w.notes.flush()
    nid = w.notes.current
    assert w.session.ws.notes[nid].text.text() == "typed locally"
    # a change arriving from another device merges into the open editor
    other = Change("ffff", 1, 10_000, nid, {"t": "ins", "c": 10_000, "r": "ffff", "o": [0, ""], "s": "Remote: "})
    w.session.ws.receive([other])
    app.processEvents()
    app.processEvents()
    assert w.notes.editor.toPlainText() == "Remote: typed locally"
    for key in ["sync", "history", "lab", "settings", "notes"]:
        w.go(key)
        app.processEvents()
    w.lab.ops.setValue(300)
    w.lab.run(synchronous=True)
    assert w.lab.s_result.value.text() == "Converged"
    w.close()

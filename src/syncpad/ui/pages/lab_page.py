"""Convergence lab: simulate replicas editing over a bad network and check they converge."""
from __future__ import annotations

from PySide6.QtWidgets import QDoubleSpinBox, QGridLayout, QHBoxLayout, QPlainTextEdit, QSpinBox, QVBoxLayout, QWidget

from ...core.lab import benchmark, simulate
from ..kit.charts import BarChart, LineChart
from ..kit.widgets import Card, PageHeader, StatCard, button, label, page_layout, scroll_page
from ..kit.worker import run_in_thread


class LabPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.win = window
        inner = QWidget()
        lay = page_layout(inner)
        lay.addWidget(PageHeader("Convergence lab", "Simulated replicas edit the same note while the network delays, reorders "
                                                    "and duplicates messages and splits the replicas into partitions. "
                                                    "At the end every replica must hold exactly the same text."))
        self.replicas = QSpinBox()
        self.replicas.setRange(2, 12)
        self.replicas.setValue(5)
        self.ops = QSpinBox()
        self.ops.setRange(100, 20000)
        self.ops.setSingleStep(500)
        self.ops.setValue(2000)
        self.partition = QDoubleSpinBox()
        self.partition.setRange(0, 0.9)
        self.partition.setSingleStep(0.1)
        self.partition.setValue(0.3)
        self.dup = QDoubleSpinBox()
        self.dup.setRange(0, 0.9)
        self.dup.setSingleStep(0.05)
        self.dup.setValue(0.15)
        self.seed = QSpinBox()
        self.seed.setRange(1, 10**6)
        self.run_btn = button("Run simulation", "filled", "play")
        self.bench_btn = button("Measure speed", "tonal", "speed")
        card = Card()
        grid = QGridLayout()
        for i, (name, w) in enumerate([("Replicas", self.replicas), ("Edits", self.ops), ("Partition chance", self.partition),
                                       ("Duplicate chance", self.dup), ("Seed", self.seed)]):
            grid.addWidget(label(name, "muted"), 0, i)
            grid.addWidget(w, 1, i)
        card.add(grid)
        row = QHBoxLayout()
        row.addWidget(self.run_btn)
        row.addWidget(self.bench_btn)
        row.addStretch(1)
        card.add(row)
        lay.addWidget(card)
        stats = QHBoxLayout()
        self.s_result = StatCard("Result", "–", "check")
        self.s_msgs = StatCard("Messages delivered", "–", "network")
        self.s_pending = StatCard("Max waiting changes", "–", "clock")
        self.s_time = StatCard("Time", "–", "speed")
        for s in (self.s_result, self.s_msgs, self.s_pending, self.s_time):
            stats.addWidget(s)
        lay.addLayout(stats)
        self.div = LineChart("Distinct versions of the note across replicas", "edits", "versions", fill=True)
        self.div.setMinimumHeight(240)
        self.per = BarChart("Edits made by each replica")
        self.per.setMinimumHeight(220)
        charts = Card()
        charts.add(self.div)
        charts.add(self.per)
        lay.addWidget(charts)
        self.final = QPlainTextEdit()
        self.final.setReadOnly(True)
        self.final.setMaximumHeight(140)
        out = Card()
        out.add(label("Final text (identical on every replica)", "title"))
        out.add(self.final)
        lay.addWidget(out)
        lay.addStretch(1)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(scroll_page(inner))
        self.run_btn.clicked.connect(self.run)
        self.bench_btn.clicked.connect(self.bench)
        self._worker = None

    def run(self, synchronous: bool = False):
        args = dict(replicas=self.replicas.value(), ops=self.ops.value(), partition=self.partition.value(),
                    duplicate=self.dup.value(), seed=self.seed.value())
        if synchronous:
            self._show(simulate(**args))
            return
        self.run_btn.setEnabled(False)
        self.s_result.set("running…")
        self._worker = run_in_thread(lambda w: simulate(**args), on_result=self._show,
                                     on_error=lambda e: self.win.toast(e, "error"))

    def _show(self, r):
        self.run_btn.setEnabled(True)
        self.s_result.set("Converged" if r.converged else "DIVERGED", f"{r.replicas} replicas · {r.final_length:,} chars")
        self.s_msgs.set(f"{r.messages:,}", f"{r.duplicates:,} duplicates")
        self.s_pending.set(f"{r.max_pending:,}", "out-of-order changes held back")
        self.s_time.set(f"{r.seconds:.2f} s", f"{r.ops:,} edits")
        step = max(1, r.ops // max(1, len(r.divergence) - 1))
        self.div.set_series("versions", [(i * step, v) for i, v in enumerate(r.divergence)])
        self.per.set_data([f"R{i + 1}" for i in range(r.replicas)], [float(x) for x in r.changes_per_replica])
        self.final.setPlainText(r.final_text)
        self.win.toast("All replicas converged" if r.converged else "Replicas diverged", "success" if r.converged else "error")

    def bench(self):
        self.bench_btn.setEnabled(False)

        def done(res):
            self.bench_btn.setEnabled(True)
            self.win.toast(f"Typing {res['typing_ops_per_s']:,.0f} chars/s · merging {res['merge_changes_per_s']:,.0f} changes/s", "info", 6000)

        self._worker = run_in_thread(lambda w: benchmark(20000), on_result=done, on_error=lambda e: self.win.toast(e, "error"))

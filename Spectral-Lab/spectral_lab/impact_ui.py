"""Read-only impact workspace for Spectral Lab continuous recordings."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore as C, QtGui as G, QtWidgets as W

from .bench_ui import Job
from .impact_review import Rules, load_review, scan
from .instruments import button, row, select, text
from .plots import BLUE, GOLD, MINT, chart, trace

ROOT = Path(__file__).resolve().parents[1]
RED = "#ff998e"
DASH = C.Qt.PenStyle.DashLine


def field(lo, hi, value, step, decimals, unit):
    control = W.QDoubleSpinBox()
    control.setDecimals(decimals)
    control.setRange(lo, hi)
    control.setSingleStep(step)
    control.setSuffix(unit)
    control.setValue(value)
    control.setKeyboardTracking(False)
    return control


def tint(label, color):
    label.setStyleSheet(f"color:{color};font-weight:600")
    return label


def fitted(label):
    policy = W.QSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Preferred)
    policy.setHorizontalStretch(1)
    label.setSizePolicy(policy)
    return label


class ImpactTesting(W.QWidget):
    rules_changed = C.pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.review = self.job = self.last = None
        self.dirty = False
        self.initialized = False
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)
        self.open_button = button("Open…", self.choose, "primary")
        self.recent = button("Last capture", lambda: self.open_path(self.last))
        self.file = fitted(text("Open a continuous AI0 recording or a saved review.", "muted"))
        self.save_button = button("Save review…", self.save)
        self.csv = button("Export CSV…", lambda: self.save(export=True))
        layout.addLayout(row(self.open_button, self.recent, self.file, self.save_button, self.csv))
        body = W.QHBoxLayout()
        body.setSpacing(14)
        layout.addLayout(body, 1)

        panel = W.QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(346)
        body.addWidget(panel)
        left = W.QVBoxLayout(panel)
        left.setContentsMargins(12, 12, 12, 12)
        left.setSpacing(8)
        self.count = text("STRIKES", "tag")
        self.good = tint(text("0 accepted"), MINT)
        self.bad = tint(text("0 rejected"), RED)
        left.addLayout(row(self.count, None, self.good, self.bad))
        self.table = W.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Hit", "Time (s)", "Peak (V)", "−10 dB", "Decision"])
        self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.horizontalHeader().setSectionResizeMode(W.QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setStyleSheet("QHeaderView::section {padding:4px 0;} QTableWidget::item {padding:0;}")
        for col, width in enumerate((34, 62, 62, 66, 76)):
            self.table.setColumnWidth(col, width)
        self.table.horizontalHeaderItem(3).setToolTip("First −10 dB crossing in Hz")
        self.table.currentCellChanged.connect(self.draw)
        left.addWidget(self.table, 1)
        self.summary = text("No strikes selected", "muted")
        left.addWidget(self.summary)
        left.addSpacing(5)
        self.rescan = button("Trigger…", self.retrigger)
        left.addLayout(row(text("ACCEPTANCE LIMITS", "tag"), None, self.rescan))
        self.minimum = field(0, 10, .2, .05, 3, " V")
        self.secondary = field(1, 100, 10, 1, 1, " %")
        self.target = field(0, 6400, 500, 50, 0, " Hz")
        self.target.setSpecialValueText("Off")
        self.secondary.setToolTip("Relative to the first peak. After release, at least 2 ms apart.")
        self.target.setToolTip("Required first −10 dB crossing. Set to zero to disable.")
        grid = W.QFormLayout()
        grid.setVerticalSpacing(6)
        for name, widget in (("Minimum peak", self.minimum), ("Second contact", self.secondary),
                             ("Band at −10 dB", self.target)):
            grid.addRow(text(name, "muted"), widget)
            widget.valueChanged.connect(self.regrade)
        left.addLayout(grid)
        self.defaults = button("Defaults", lambda: self.set_rules(Rules()))
        left.addLayout(row(text("Also used on the next run", "muted"), None, self.defaults))

        right = W.QVBoxLayout()
        right.setSpacing(7)
        body.addLayout(right, 1)
        self.title = text("Impact review", "heading")
        self.decision = fitted(text(""))
        self.accept = button("Accept", lambda: self.decide(True))
        self.reject = button("Reject", lambda: self.decide(False), "stop")
        self.reset = button("Auto", lambda: self.decide(None))
        self.reset.setToolTip("Restore the automatic decision for this strike.")
        right.addLayout(row(self.title, self.decision, self.accept, self.reject, self.reset))
        self.reason = text("Choose Open to inspect an AI0 hammer recording.", "readout")
        self.reason.setWordWrap(True)
        right.addWidget(self.reason)
        self.channel = select(["AI0"])
        self.metrics = fitted(text("", "muted"))
        self.zoom = select(["Contacts", "Main peak", "Second peak", "Full window"])
        right.addLayout(row(self.channel, self.metrics, self.zoom))
        self.time = chart("AI0", "V", "Time from trigger", "ms")
        right.addWidget(self.time, 1)
        self.max_hz = select(["1,000 Hz", "2,000 Hz", "6,400 Hz"])
        right.addLayout(row(text("Hammer spectrum", "heading"), None,
                            tint(text("━  Selected"), MINT), tint(text("━  Accepted median"), BLUE),
                            self.max_hz))
        self.freq = chart("Relative", "dB", "Frequency", "Hz")
        right.addWidget(self.freq, 1)
        self.band_info = text("", "muted")
        right.addWidget(self.band_info)
        self.status = fitted(text("Read-only   /   No hardware access", "muted"))
        layout.addWidget(self.status)
        for widget in (self.zoom, self.channel, self.max_hz):
            widget.currentIndexChanged.connect(self.draw)
        self.controls()
        self.draw()

    def controls(self):
        idle = self.job is None
        self.open_button.setEnabled(idle)
        self.recent.setEnabled(idle and self.last is not None)
        for widget in (self.minimum, self.secondary, self.target, self.table, self.defaults):
            widget.setEnabled(idle)
        self.rescan.setEnabled(idle and self.review is not None)
        for widget in (self.save_button, self.csv):
            widget.setEnabled(idle and bool(self.review and self.review.strikes))

    def enter(self, last):
        self.last = last
        self.controls()
        if not self.initialized:
            self.initialized = True
            candidate = last or ROOT / "hammer-checkout-01.h5"
            if Path(candidate).is_file():
                self.open_path(candidate)

    def choose(self):
        folder = self.review.path.parent if self.review else ROOT
        name, _ = W.QFileDialog.getOpenFileName(self, "Open impact data", str(folder),
                                                "Impact data (*.h5 *.hdf5 *.review.json)")
        if name:
            self.open_path(name)

    def discard_ok(self):
        if not self.dirty:
            return True
        choices = W.QMessageBox.StandardButton
        answer = W.QMessageBox.question(self, "Unsaved impact review", "Save your review changes?",
                                        choices.Save | choices.Discard | choices.Cancel, choices.Save)
        return answer == choices.Discard or (answer == choices.Save and self.save())

    def retrigger(self):
        t = self.review.trigger
        volts, ok = W.QInputDialog.getDouble(
            self, "Rescan AI0", f"Threshold in V   /   {t.pre_ms} ms pretrigger   /   {t.hold_ms} ms holdoff\n"
            "Rescanning resets individual decisions.", t.threshold, .001, 10., 3)
        if ok and volts != t.threshold:
            self.open_path(self.review.path, replace(t, threshold=volts))

    def open_path(self, path, trigger=None):
        if self.job or not self.discard_ok():
            return
        path = Path(path)
        limits = self.rules() if trigger is not None else None
        self.job = Job(self, lambda: load_review(path) if path.name.endswith(".review.json")
                       else scan(path, limits, trigger))
        self.job.finished.connect(self.loaded)
        self.rescanning = trigger is not None
        self.controls()
        self.draw()
        self.status.setText(f"Scanning {path.name} for AI0 impacts…")
        self.job.start()

    def loaded(self):
        job, self.job = self.job, None
        job.deleteLater()
        if job.error:
            self.controls()
            self.draw()
            self.status.setText("Could not load. " + job.error)
            self.status.setToolTip(job.error)
            return
        self.show_review(job.result)
        if self.rescanning:
            self.changed()

    def show_review(self, review):
        self.review, self.dirty = review, False
        self.set_rules(review.rules, update=False)
        with C.QSignalBlocker(self.channel):
            self.channel.clear()
            for c in review.channels:
                if c.enabled:
                    self.channel.addItem(c.key, c.index)
                    self.channel.setItemData(self.channel.count()-1, c.label, C.Qt.ItemDataRole.ToolTipRole)
        self.controls()
        self.refresh(0)

    def save(self, *_args, export=False):
        suffix = ".csv" if export else ".review.json"
        name, _ = W.QFileDialog.getSaveFileName(self, "New impact file",
                                                str(self.review.path.with_suffix(suffix)), f"Review (*{suffix})")
        if not name:
            return False
        try:
            if export:
                self.review.export(name)
            else:
                self.review.save(name)
                self.dirty = False
                self.save_button.setText("Save review…")
            self.status.setText("Saved " + name)
            return True
        except (OSError, ValueError) as exc:
            self.status.setText("Choose a new filename. " + str(exc))
            return False

    def rules(self):
        return Rules(self.minimum.value(), self.secondary.value(), int(self.target.value()))

    def set_rules(self, rules, update=True):
        for field, value in ((self.minimum, rules.minimum_v), (self.secondary, rules.secondary_pct),
                             (self.target, rules.bandwidth_hz)):
            with C.QSignalBlocker(field):
                field.setValue(value)
        if update:
            self.regrade()
        else:
            self.rules_changed.emit(self.rules())

    def regrade(self):
        rules = self.rules()
        self.rules_changed.emit(rules)
        if self.review and self.review.rules != rules:
            self.review.apply(rules)
            self.changed()
            self.refresh(self.table.currentRow())

    def changed(self):
        self.dirty = bool(self.review.strikes)
        self.save_button.setText("Save review…" + (" *" if self.dirty else ""))

    def decide(self, state):
        i = self.table.currentRow()
        if i >= 0 and self.review.strikes[i].override is not state:
            self.review.strikes[i] = self.review.strikes[i].decide(state)
            self.changed()
            self.refresh(i)

    def refresh(self, index):
        r = self.review
        self.file.setText(f"{r.path.name}    /    {r.source}    /    {r.size/r.rate:.2f} s")
        self.file.setToolTip(str(r.path))
        self.save_button.setText("Save review…" + (" *" if self.dirty else ""))
        self.count.setText(f"{len(r.strikes)} HITS")
        accepted = r.accepted
        self.good.setText(f"{len(accepted)} accepted")
        self.bad.setText(f"{len(r.strikes)-len(accepted)} rejected")
        self.median = np.median([s.db for s in accepted], axis=0) if accepted else None
        median = np.median([s.band if s.band is not None else s.hz[-1] for s in accepted]) if accepted else None
        self.summary.setText(f"Accepted   /   median −10 dB at {median:,.0f} Hz"
                             if accepted else "No accepted strikes")
        with C.QSignalBlocker(self.table):
            self.table.setRowCount(len(r.strikes))
            for i, s in enumerate(r.strikes):
                result = ("Accept" if s.accepted else "Reject") + (" *" if s.override is not None else "")
                values = (f"{i+1:02}", f"{s.event.sample/r.rate:.3f}", f"{s.peak_v:.3f}",
                          f"{s.band:.0f}" if s.band is not None else ">6400", result)
                for j, value in enumerate(values):
                    item = W.QTableWidgetItem(value)
                    item.setTextAlignment(C.Qt.AlignmentFlag.AlignCenter)
                    item.setToolTip("   /   ".join(s.reasons) or "All checks passed")
                    if j == 4:
                        item.setForeground(G.QColor(MINT if s.accepted else RED))
                    self.table.setItem(i, j, item)
            if r.strikes:
                self.table.setCurrentCell(max(0, index), 0)
        t = r.trigger
        detail = f"AI0   /   {r.rate:,.0f} S/s   /   Trigger ±{t.threshold:.3f} V   /   " \
                 f"−{t.pre_ms} to +100 ms   /   {t.hold_ms} ms holdoff   /   * Manual decision"
        if r.incomplete:
            detail += f"   /   {r.incomplete} incomplete excluded"
        self.status.setText(detail)
        self.status.setToolTip(detail)
        self.draw()

    def draw(self, *_):
        i = self.table.currentRow()
        r = self.review
        s = r.strikes[i] if r and 0 <= i < len(r.strikes) else None
        self.time.clear()
        self.freq.clear()
        for w in (self.channel, self.zoom, self.max_hz, self.reject):
            w.setEnabled(s is not None and self.job is None)
        self.accept.setEnabled(bool(s and not s.faults and not self.job))
        self.reset.setEnabled(bool(s and s.override is not None and not self.job))
        if s is None:
            self.title.setText("Impact review")
            for w in (self.metrics, self.decision, self.band_info):
                w.clear()
            if r:
                self.reason.setText("No complete impacts. Lower the trigger or check the AI0 record.")
            return
        self.title.setText(f"Hit {i+1:02}")
        source = "Manual" if s.override is not None else "Auto"
        tint(self.decision, MINT if s.accepted else RED).setText(
            ("ACCEPTED" if s.accepted else "REJECTED") + "   /   " + source)
        reasons = list(s.reasons)
        if s.secondary is not None:
            delay = (s.secondary - s.peak) * 1000 / r.rate
            reasons.append(f"Second peak {s.event.raw[0, s.secondary]:.3f} V   ·   "
                           f"{s.ratio_pct:.1f}%   ·   +{delay:.2f} ms")
        if s.override is not None:
            reasons.insert(0, "Automatic checks failed" if s.reasons else "Automatic checks passed")
        self.reason.setText("   /   ".join(reasons) or "Single pulse. All enabled checks passed.")
        width = "—" if s.width_ms is None else f"{s.width_ms:.2f} ms"
        self.metrics.setText(f"AI0 peak {s.peak_v:.3f} V    /    FWHM {width}    /    "
                             f"Noise {s.noise_v*1000:.2f} mV rms")
        self.plot_time(r, s)
        self.plot_spectrum(r, s)

    def plot_time(self, r, s):
        channel = self.channel.currentData()
        volts = s.event.raw[channel]
        t = (np.arange(len(volts)) - s.event.pre) * 1000 / r.rate
        self.time.setLabel("left", f"AI{channel}", units="V")
        self.zoom.model().item(2).setEnabled(s.secondary is not None)
        view = self.zoom.currentIndex()
        if view == 2 and s.secondary is None:
            with C.QSignalBlocker(self.zoom):
                self.zoom.setCurrentIndex(0)
            view = 0
        if view == 3 or (view == 0 and channel):
            lo, hi = t[0], t[-1]
        elif view == 0:
            lo, hi = -2., t[s.secondary if s.secondary is not None else s.peak] + 4
        else:
            at = t[s.peak if view == 1 else s.secondary]
            lo, hi = at-3, at+3
        visible = volts[(t >= lo) & (t <= hi)]
        pad = max(float(np.ptp(visible)) * .14, 1e-6)
        self.time.setXRange(lo, hi, padding=0)
        self.time.setYRange(visible.min()-pad, visible.max()+pad, padding=0)
        self.time.addLine(x=0., pen=pg.mkPen("#617994", style=DASH))
        trace(self.time, t, volts, BLUE if channel else MINT)
        for pos, color in ((s.peak, MINT), (s.secondary, GOLD)):
            if pos is not None:
                self.time.plot([t[pos]], [volts[pos]], pen=None, symbol="o", symbolSize=8,
                               symbolPen=color, symbolBrush=color)

    def plot_spectrum(self, r, s):
        hi = (1000, 2000, 6400)[self.max_hz.currentIndex()]
        self.freq.setXRange(0, hi, padding=0)
        self.freq.setYRange(-50, 3, padding=0)
        band = r.rules.bandwidth_hz
        if band:
            zone = W.QGraphicsRectItem(0, -10, band, 10)
            zone.setBrush(G.QColor(76, 224, 195, 22))
            zone.setPen(pg.mkPen(None))
            self.freq.addItem(zone)
            self.freq.addLine(x=band, pen=pg.mkPen(GOLD, style=DASH))
        self.freq.addLine(y=-10, pen=pg.mkPen("#9daec6", style=DASH))
        if self.median is not None:
            self.freq.plot(s.hz, self.median, pen=pg.mkPen(BLUE, width=2, style=DASH))
        trace(self.freq, s.hz, s.db, MINT)
        if s.band is not None:
            self.freq.plot([s.band], [-10], pen=None, symbol="o", symbolSize=7,
                           symbolPen=MINT, symbolBrush=MINT)
        value = f"{s.band:,.0f}" if s.band is not None else ">6,400"
        goal = f"{band:,} Hz target" if band else "Band check off"
        self.band_info.setText(f"Selected −10 dB at {value} Hz    /    {goal}    /    "
                               f"Δf {s.hz[0]:.2f} Hz    /    AI0 relative to peak")

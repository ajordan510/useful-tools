"""Spectral Lab instrumentation and acquisition desktop."""

from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore as C, QtWidgets as W

from . import __version__
from .bench import inventory
from .bench_ui import HardwareCheck, Job
from .capture import RATE
from .impact_review import Rules, assess, relative_spectrum
from .impact_ui import ImpactTesting
from .instruments import COLORS, Instrumentation, button, row, select, text
from .live import Trigger, Monitor, demo, spectrum, BLOCK
from .plots import chart
from .session import Session, frame

STYLE = """
QLabel#title {font-size:20px; font-weight:600;}
QPushButton:checked {border-color:#51dfc5; color:#80f3dc; background:#14383e;}
QPushButton#stop:enabled {color:#ffafb0; border-color:#b8646b;}
QPushButton#record:enabled {color:#ffd4ba; background:#412733; border-color:#944957;}
QLineEdit, QSpinBox, QDoubleSpinBox {background:#17293d; color:#ecf3ff;
 border:1px solid #304864; padding:6px; border-radius:4px;}
QLineEdit:disabled, QComboBox:disabled {color:#70839b; background:#132031;}
QCheckBox {spacing:7px; padding:3px 0;}
QLabel#timer {font: bold 15px Consolas; color:#cdfbf2;}
QLabel#attention {color:#ffc088; background:#3a2b24; padding:8px; border-radius:5px;}
QComboBox {padding:6px 9px;}
QToolTip {background:#e0ecf3; color:#0c151d;}
"""


def spin(lo, hi, value, suffix):
    item = W.QSpinBox()
    item.setRange(lo, hi)
    item.setValue(value)
    item.setSuffix(suffix)
    item.setKeyboardTracking(False)
    return item


def scaled(value):
    return f"{value:.4g}"


class Acquisition(W.QWidget):
    busy = C.pyqtSignal(bool)

    def __init__(self, instruments):
        super().__init__()
        self.instruments = instruments
        self.rules = Rules()
        self.last_capture = None
        self.worker = self.scan_job = self.current = None
        self.timer = C.QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.refresh)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)
        self.source = select(["Simulation", "USB-4431", "Replay"])
        self.source.setMinimumWidth(130)
        self.tip = select(["Soft", "Medium", "Hard"], "Medium")
        self.device = select([])
        self.device.setMinimumWidth(125)
        self.scan = button("Scan NI", self.discover)
        self.start = button("Start monitor", self.start_run, "primary")
        self.record = button("Record HDF5…", self.record_run, "record")
        self.stop = button("Stop", self.stop_run, "stop")
        self.clock = text("0.00 s", "timer")
        self.tip_title = text("Virtual tip", "muted")
        layout.addLayout(row(text("SOURCE", "tag"), self.source, self.tip_title,
                             self.tip, self.device, self.scan, None, self.clock,
                             self.start, self.record, self.stop))
        self.status = text("", "readout")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(C.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        body = W.QHBoxLayout()
        body.setSpacing(12)
        layout.addLayout(body, 1)
        sidebar = W.QFrame()
        sidebar.setObjectName("panel")
        sidebar.setFixedWidth(310)
        body.addWidget(sidebar)
        left = W.QVBoxLayout(sidebar)
        left.setContentsMargins(14, 12, 14, 12)
        left.setSpacing(8)
        left.addWidget(text("INPUT LEVELS    /    LAST 1 s", "tag"))
        levels = W.QGridLayout()
        self.metrics = []
        for j, title in enumerate(["Input", "Unit", "RMS", "Peak", "Range"]):
            levels.addWidget(text(title, "muted"), 0, j)
        for i, color in enumerate(COLORS):
            fields = [text("—") for _ in range(5)]
            fields[0].setText(f"AI{i}")
            fields[0].setStyleSheet(f"color:{color};font-weight:bold")
            for j, widget in enumerate(fields):
                if j >= 2:
                    widget.setStyleSheet("font:12px Consolas")
                levels.addWidget(widget, i+1, j)
            self.metrics.append(fields)
        left.addLayout(levels)
        self.health = text("", "muted")
        self.health.setWordWrap(True)
        left.addWidget(self.health)
        left.addSpacing(6)
        left.addWidget(text("VIEW CHANNEL", "tag"))
        self.focus = select([])
        left.addWidget(self.focus)
        self.volts = W.QCheckBox("Show raw volts")
        left.addWidget(self.volts)
        left.addSpacing(4)
        self.trigger = W.QCheckBox("Detect impacts on AI0")
        self.trigger.setToolTip("Trigger on absolute raw volts. Set acceptance limits in Impact testing.")
        self.trigger.setChecked(True)
        left.addWidget(self.trigger)
        self.threshold = W.QDoubleSpinBox()
        self.threshold.setDecimals(3)
        self.threshold.setRange(.001, 10.)
        self.threshold.setSingleStep(.01)
        self.threshold.setValue(.1)
        self.threshold.setSuffix(" V")
        self.pre = spin(1, 200, 50, " ms")
        self.hold = spin(100, 5000, 500, " ms")
        settings = W.QFormLayout()
        settings.setVerticalSpacing(6)
        for title, field in (("Threshold  |V|", self.threshold), ("Pretrigger", self.pre),
                             ("Holdoff", self.hold)):
            settings.addRow(text(title, "muted"), field)
        left.addLayout(settings)
        self.hits = text("0 hits", "readout")
        self.hits.setToolTip("Automatic quality checks on the 100 ms post-trigger record. "
                            "Open Impact testing after stopping to review a saved file.")
        self.hits.setWordWrap(True)
        left.addWidget(self.hits)
        left.addStretch()
        right = W.QVBoxLayout()
        right.setSpacing(7)
        body.addLayout(right, 1)
        self.plot_title = text("Time history", "heading")
        self.view = select(["Stacked inputs", "Time history", "Latest impact"])
        self.span = select(["0.25 s", "1 s", "2 s", "5 s"], "2 s")
        right.addLayout(row(self.plot_title, None, self.view, self.span))
        self.time_plot = chart("Signal", "V", "Relative time", "s")
        self.time_curve = self.time_plot.plot([], [], pen=COLORS[0])
        self.stacked = []
        for color in COLORS:
            curve = self.time_plot.plot([], [], pen=pg.mkPen(color, width=1.25))
            curve.setDownsampling(auto=True, method="peak")
            self.stacked.append(curve)
        self.time_curve.setDownsampling(auto=True, method="peak")
        self.time_plot.setMouseEnabled(x=False, y=False)
        right.addWidget(self.time_plot, 1)
        self.mode = select(["FFT RMS", "PSD", "Hit spectrum"], "PSD")
        self.res = select(["1 Hz", "2 Hz", "4 Hz", "10 Hz"], "2 Hz")
        self.averages = select(["1", "2", "4", "8"], "4")
        self.band = select(["500 Hz", "1,000 Hz", "2,000 Hz", "6,400 Hz"], "1,000 Hz")
        self.avg_info = text("Hann", "muted")
        right.addLayout(row(self.mode, self.avg_info, None, text("Δf", "muted"), self.res,
                            text("Avg", "muted"), self.averages, text("Max", "muted"), self.band))
        self.freq_plot = chart("PSD", "V²/Hz", "Frequency", "Hz")
        self.freq_plot.setMouseEnabled(x=False, y=False)
        self.freq_curve = self.freq_plot.plot([], [], pen=COLORS[0])
        right.addWidget(self.freq_plot, 1)
        self.detail = text("", "muted")
        right.addWidget(self.detail)
        self.source.currentIndexChanged.connect(self.select_source)
        self.trigger.toggled.connect(self.controls)
        self.trigger.toggled.connect(self.preview)
        for control in (self.threshold, self.pre, self.hold):
            control.valueChanged.connect(self.preview)
        for item in (self.focus, self.view, self.span, self.mode, self.res, self.averages, self.band):
            item.currentIndexChanged.connect(self.draw)
        self.volts.toggled.connect(self.draw)
        self.tip.currentIndexChanged.connect(self.preview)
        self.select_source()

    def notice(self, value, warn=False):
        self.status.setText(str(value))
        self.status.setObjectName("attention" if warn else "readout")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def settings(self):
        if self.trigger.isChecked():
            return Trigger(self.threshold.value(), self.pre.value(), self.hold.value())
        return None

    def controls(self, *_):
        idle = self.worker is None and self.scan_job is None
        hardware = self.source.currentText() == "USB-4431"
        replay = self.source.currentText() == "Replay"
        for item in (self.source, self.tip, self.device, self.scan, self.trigger):
            item.setEnabled(idle)
        for item in (self.threshold, self.pre, self.hold):
            item.setEnabled(idle and self.trigger.isChecked())
        ready = not hardware or self.device.currentData() is not None
        self.start.setText("Open & replay…" if replay else "Start monitor")
        self.start.setEnabled(idle and ready)
        self.stop.setEnabled(self.worker is not None and not self.worker.halt.is_set())
        can_record = idle or (self.worker and not self.worker.destination and not self.worker.halt.is_set())
        self.record.setEnabled(bool(ready and not replay and can_record))
        self.busy.emit(not idle)

    def clear(self):
        self.current = None
        self.focus.clear()
        self.clock.setText("0.00 s")
        self.time_curve.clear()
        for curve in self.stacked:
            curve.clear()
        self.freq_curve.clear()
        self.plot_title.setText("Time history")
        self.hits.setText("No impacts")
        self.detail.clear()
        self.health.clear()
        self.avg_info.setText("Hann")
        for fields in self.metrics:
            for field in fields[1:]:
                field.setText("—")

    def select_source(self, *_):
        self.clear()
        source = self.source.currentText()
        for item in (self.device, self.scan):
            item.setVisible(source == "USB-4431")
        for item in (self.tip, self.tip_title):
            item.setVisible(source == "Simulation")
        self.controls()
        if source == "Simulation":
            self.preview()
        elif source == "Replay":
            self.notice("Read-only playback   /   Open a voltage check or a continuous HDF5 file.")
        else:
            self.notice("USB-4431   /   Scan NI, verify the selected device and review inputs before starting.")
            self.set_focus(self.instruments.channels())

    def preview(self, *_):
        if self.worker or self.source.currentText() != "Simulation":
            return
        try:
            monitor = Monitor(self.instruments.channels(), RATE, self.settings())
            example = demo(0, self.tip.currentText())
            for i in range(0, RATE * 2, BLOCK):
                monitor.push(i, example[:, i:i+BLOCK])
            q = assess(monitor.last_hit, RATE, monitor.channels, self.rules) if monitor.last_hit else None
            self.present(frame(monitor, "Simulation", quality=q, accepted=int(bool(q and q.accepted))))
            self.notice("SIMULATION PREVIEW   /   Two seconds of synthetic data. Start monitor to stream.")
        except ValueError as exc:
            self.clear()
            self.notice(exc, True)

    def discover(self):
        self.device.clear()
        self.scan_job = Job(self, inventory)
        self.scan_job.finished.connect(self.scanned)
        self.controls()
        self.notice("Scanning NI-DAQmx…")
        self.scan_job.start()

    def scanned(self):
        job, self.scan_job = self.scan_job, None
        job.deleteLater()
        if job.error:
            self.notice(job.error, True)
        else:
            version, devices = job.result
            for device in devices:
                if device.eligible:
                    self.device.addItem(f"{device.name}  /  {device.serial:X}", device)
            if self.device.count():
                self.notice(f"NI-DAQmx {version}   /   Verify the device name and serial. No task started.")
            else:
                self.notice("No physical USB-4431 found. Check USB and NI MAX.", True)
        self.controls()

    def confirm(self, channels, device):
        requested = tuple(c.index for c in channels if c.powered)
        lines = [f"{device.name}   /   USB-4431   /   serial {device.serial:X}",
                 "±10 V inputs   /   12,800 samples/s   /   no analog output", ""]
        for c in channels:
            if c.enabled:
                power = "AC + 2.1 mA IEPE" if c.powered else c.coupling + ", IEPE off"
                lines.append(f"{c.key}   {c.label}   {c.model}   /   {power}   /   {c.units}")
        lines.extend(["", "Disabled inputs are configured AC with IEPE off and excluded from the file.",
                      "Close other DAQ tasks. Keep AO disconnected. Check the wiring before starting."])
        if requested:
            lines.extend(["", "This will energize " + ", ".join(f"AI{i}" for i in requested) + ".",
                          "Confirm the connected sensors support 2.1 mA IEPE and the available",
                          "compliance voltage. Verify polarity and disconnect external power.",
                          "Stop and verify power is off before changing connections."])
        box = W.QMessageBox(self)
        box.setWindowTitle("Confirm sensor excitation" if requested else "Confirm input monitoring")
        box.setTextFormat(C.Qt.TextFormat.PlainText)
        box.setText("\n".join(lines))
        approve = box.addButton("Enable 2.1 mA and start" if requested else "Start with IEPE off",
                                W.QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(W.QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.exec()
        return requested if box.clickedButton() is approve else None

    def record_run(self):
        job = self.worker
        name, _ = W.QFileDialog.getSaveFileName(self, "New raw recording", "time-history.h5",
                                                "HDF5 (*.h5 *.hdf5)")
        if not name or job is not self.worker:
            return
        path = Path(name)
        if path.exists() or path.suffix.lower() not in (".h5", ".hdf5"):
            self.notice("Choose a new .h5 filename. Existing files are preserved.", True)
            return
        if job:
            job.destination = path
            self.controls()
        else:
            self.start_run(path=path)

    def start_run(self, *_args, path=None):
        if self.worker or self.scan_job:
            return
        source = self.source.currentText()
        confirmed, device, replay = (), None, None
        try:
            channels = self.instruments.channels()
        except ValueError as exc:
            self.notice(exc, True)
            return
        if source == "Replay":
            replay, _ = W.QFileDialog.getOpenFileName(self, "Replay voltage or time history", "",
                                                       "HDF5 (*.h5 *.hdf5)")
            if not replay:
                return
        elif source == "USB-4431":
            device = self.device.currentData()
            if device is None:
                return
            confirmed = self.confirm(channels, device)
            if confirmed is None:
                return
        self.clear()
        self.view.setCurrentIndex(0)
        self.worker = Session(source, channels, self.settings(), device=device,
                              confirmed=confirmed, replay=replay, path=path, tip=self.tip.currentText(),
                              rules=self.rules)
        self.worker.finished.connect(self.finished)
        self.worker.status.connect(self.stream_status)
        self.worker.recording.connect(self.recording_started)
        self.notice("Starting " + source + "…")
        self.controls()
        self.timer.start()
        self.worker.start()

    def stream_status(self, message):
        if self.worker and not self.worker.halt.is_set():
            power = self.worker.confirmed
            self.notice(message + ("   /   IEPE requested on " +
                        ", ".join(f"AI{i}" for i in power) if power else ""), bool(power))

    def recording_started(self, path):
        if self.worker:
            self.stream_status(f"RECORDING   /   {self.worker.source}   /   {Path(path).name}")

    def stop_run(self):
        if self.worker:
            self.worker.halt.set()
            self.notice("Stopping acquisition and closing the recording…")
            self.controls()

    def refresh(self):
        if self.worker and self.worker.latest is not None and self.worker.latest is not self.current:
            self.present(self.worker.latest)

    def finished(self):
        self.timer.stop()
        self.refresh()
        job, self.worker = self.worker, None
        job.deleteLater()
        shutdown = ""
        if job.iepe_off:
            names = ", ".join(f"AI{i}" for i in job.iepe_off)
            shutdown = f" DAQmx reported IEPE off (0 mA) on {names}."
        if job.error:
            self.notice(f"Stopped. {job.error}{shutdown}", True)
        else:
            message = f"{job.description} stopped.{shutdown}"
            if job.recorder:
                message += f" Saved {job.recorder.count:,} samples per input to {job.recorder.path}"
                if job.channels[0].enabled and job.recorder.count:
                    self.last_capture = job.recorder.path
            elif job.destination:
                message += " No data received. No recording created."
            self.notice(message)
        self.controls()

    def set_focus(self, channels):
        selected = self.focus.currentData()
        with C.QSignalBlocker(self.focus):
            self.focus.clear()
            for c in channels:
                if c.enabled:
                    self.focus.addItem(f"{c.key}   /   {c.label}", c.index)
            self.focus.setCurrentIndex(max(0, self.focus.findData(selected)))

    def present(self, data):
        if self.current is None or data.channels != self.current.channels:
            self.set_focus(data.channels)
        self.current = data
        self.draw()

    def draw(self, *_):
        f = self.current
        if f is None or self.focus.currentData() is None:
            return
        self.clock.setText(f"{f.total / f.rate:,.2f} s")
        use_volts = self.volts.isChecked()
        risk = []
        for c, fields in zip(f.channels, self.metrics):
            if not c.enabled:
                for field in fields[1:]:
                    field.setText("—")
                continue
            raw = f.raw[c.index, -round(f.rate):]
            factor = 1 if use_volts else c.factor
            peak = np.max(abs(raw))
            fields[1].setText("V" if use_volts else c.units)
            fields[2].setText(scaled(np.sqrt(np.mean(raw**2)) * factor))
            fields[3].setText(scaled(peak * factor))
            fields[4].setText(f"{peak*10:.1f}%")
            if f.rail[c.index]:
                risk.append(c.key + " near limit")
            if np.ptp(raw) == 0 and len(raw) >= round(f.rate):
                risk.append(c.key + " flat")
        summary = "   /   ".join(risk) if risk else "Range uses peak volts relative to ±10 V."
        if f.missing:
            summary += " NI checks unavailable: " + ", ".join(f.missing)
        self.health.setText(summary)
        self.health.setStyleSheet("color:#ffbb69" if risk or f.missing else "")
        if f.quality:
            verdict = "Accepted" if f.quality.accepted else "Reject · " + ", ".join(f.quality.reasons)
            self.hits.setText(f"{f.accepted} accepted   /   {f.counts[0]-f.accepted} rejected\n"
                              f"Latest   /   {verdict}")
        elif f.channels[0].enabled and self.trigger.isChecked() and f.source != "Replay / Open inputs":
            self.hits.setText("Waiting for a complete impact")
        else:
            self.hits.setText("Impact detection off")
        i = self.focus.currentData()
        ch = f.channels[i]
        factor, unit = (1., "V") if use_volts else (ch.factor, ch.units)
        hit = self.view.currentText() == "Latest impact"
        stacked = self.view.currentText() == "Stacked inputs"
        self.span.setEnabled(not hit)
        self.time_curve.setPen(pg.mkPen(COLORS[i], width=1.25))
        self.freq_curve.setPen(pg.mkPen(COLORS[i], width=1.4))
        self.time_curve.setVisible(not stacked)
        for c, curve in zip(f.channels, self.stacked):
            curve.setVisible(stacked and c.enabled)
        axis = self.time_plot.getAxis("left")
        if stacked:
            self.plot_title.setText("Inputs   /   normalized per trace")
            self.time_plot.setLabel("left", "Relative peak")
            active = [c for c in f.channels if c.enabled]
            n = min(round(float(self.span.currentText().split()[0])*f.rate), f.raw.shape[1])
            t = (np.arange(n) - n + 1) / f.rate
            ticks = []
            for offset, c in enumerate(reversed(active)):
                y = f.raw[c.index, -n:]
                peak = np.max(abs(y))
                self.stacked[c.index].setData(t, offset + .42 * y / max(peak, 1e-12))
                ticks.append((offset, c.key))
            axis.setTicks([ticks])
            self.time_plot.setYRange(-.5, len(active)-.5, padding=0)
            self.time_plot.setXRange(t[0], max(t[-1], t[0] + 1/f.rate), padding=0)
        elif hit and f.hit is None:
            self.time_curve.clear()
            axis.setTicks(None)
            self.time_plot.setLabel("left", ch.key, units=unit)
            self.plot_title.setText("Waiting for a complete impact")
        else:
            axis.setTicks(None)
            self.time_plot.setLabel("left", ch.key, units=unit)
            if hit:
                y = f.hit.raw[i] * factor
                at = f.hit.pre
                title = ("Rejected" if f.quality and not f.quality.accepted else "Impact") + f"  /  {f.hit.sample/f.rate:.3f} s"
            else:
                y = f.raw[i, -round(f.rate * float(self.span.currentText().split()[0])):] * factor
                at, title = len(y)-1, ch.key + "   /   " + ch.label[:24]
            self.plot_title.setText(title)
            t = (np.arange(len(y)) - at) / f.rate
            self.time_curve.setData(t, y)
            self.time_plot.setXRange(t[0], max(t[-1], t[0] + 1/f.rate), padding=0)
            pad = max(float(np.ptp(y)) * .08, 1e-8)
            self.time_plot.setYRange(y.min()-pad, y.max()+pad, padding=0)
        density = self.mode.currentText() == "PSD"
        single = self.mode.currentText() == "Hit spectrum"
        self.res.setEnabled(not single)
        self.averages.setEnabled(not single)
        n_avg = int(self.averages.currentText())
        if single:
            result = None
            if f.hit:
                y = f.hit.raw[i]
                result = (*relative_spectrum(y, f.hit.pre, f.rate), 1)
            self.freq_plot.setLabel("left", f"{ch.key} relative", units="dB")
        else:
            result = spectrum(f.raw[i] * factor, f.rate, int(self.res.currentText().split()[0]), n_avg, density)
            self.freq_plot.setLabel("left", f"{ch.key} PSD" if density else f"{ch.key} RMS",
                                    units=unit + "²/Hz" if density else unit)
        band = int(self.band.currentText().split()[0].replace(",", ""))
        if result is None:
            self.freq_curve.clear()
            self.avg_info.setText("Awaiting hit" if single else "Filling…")
        else:
            hz, values, count = result
            n = np.searchsorted(hz, band + .001)
            self.freq_curve.setData(hz[:n], values[:n])
            self.freq_plot.setXRange(0, band, padding=0)
            self.avg_info.setText("Last hit" if single else f"Hann  {count}/{n_avg}")
        saved = f"   /   {f.saved:,} saved per input" if f.saved else ""
        kind = "Last hit · relative to peak" if single else "Rolling spectrum"
        self.detail.setText(f"{f.source}   /   {kind}   /   {f.total:,} samples per input{saved}")


class Studio(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Spectral Lab v{__version__}   /   Test & measurement")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(1040, 700)
        area = self.screen().availableGeometry()
        self.resize(min(1290, area.width()-30), min(805, area.height()-48))
        main = W.QWidget()
        self.setCentralWidget(main)
        layout = W.QVBoxLayout(main)
        layout.setContentsMargins(18, 14, 18, 12)
        layout.setSpacing(10)
        self.setup = button("Instrumentation", self.instrumentation)
        self.acquire = button("Acquisition", self.acquisition)
        self.testing = button("Impact testing", self.impact_testing)
        self.pages = (self.setup, self.acquire, self.testing)
        for btn in self.pages:
            btn.setCheckable(True)
        self.hardware = button("Hardware check", self.check)
        self.demo = button("Impact demo", self.impact)
        layout.addLayout(row(text("Spectral Lab", "brand"), text("INPUT ONLY", "badge"), None,
                             *self.pages, None, self.hardware, self.demo))
        self.stack = W.QStackedWidget()
        self.profile = Instrumentation(self.acquisition)
        self.scope = Acquisition(self.profile)
        self.impacts = ImpactTesting()
        self.impacts.rules_changed.connect(self.change_rules)
        self.scope.busy.connect(self.set_busy)
        self.stack.addWidget(self.profile)
        self.stack.addWidget(self.scope)
        self.stack.addWidget(self.impacts)
        layout.addWidget(self.stack)
        self.instrumentation()

    def set_busy(self, active):
        for b in (self.hardware, self.setup, self.demo, self.testing):
            b.setEnabled(not active)

    def change_rules(self, rules):
        self.scope.rules = rules

    def show_page(self, index):
        self.stack.setCurrentIndex(index)
        for j, btn in enumerate(self.pages):
            btn.setChecked(j == index)

    def impact_testing(self, *_):
        self.show_page(2)
        self.impacts.enter(self.scope.last_capture)

    def instrumentation(self, *_):
        self.show_page(0)

    def acquisition(self, *_):
        if self.stack.currentIndex() != 1:
            try:
                self.profile.channels()
            except ValueError as exc:
                self.profile.info.setText(str(exc))
                self.acquire.setChecked(False)
                return
            if not self.stack.currentIndex() or self.scope.source.currentText() == "Simulation":
                self.scope.select_source()
        self.show_page(1)

    def check(self):
        HardwareCheck(self).exec()

    def impact(self):
        from .__main__ import Workbench
        if not hasattr(self, "beam"):
            self.beam = Workbench()
            self.beam.setWindowModality(C.Qt.WindowModality.ApplicationModal)
        self.beam.show()
        self.beam.raise_()

    def closeEvent(self, event):
        if self.scope.worker or self.scope.scan_job:
            self.scope.stop_run()
            event.ignore()
        elif self.impacts.job or not self.impacts.discard_ok():
            event.ignore()
        else:
            super().closeEvent(event)

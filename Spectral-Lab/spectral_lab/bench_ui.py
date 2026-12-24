"""Input-only hardware commissioning, isolated from the simulated test article."""

import numpy as np
from PyQt6 import QtCore as C, QtWidgets as W

from . import __version__
from .bench import CHANNEL_PLAN, environment, inventory
from .capture import (COUNT, SETTLE_SECONDS, TAIL_SECONDS, load_snapshot, save_snapshot,
                      voltage_summary)
from .ni_windows import Driver, isolated_snapshot
from .plots import BLUE, MINT, GOLD, chart, trace


class Job(C.QThread):
    """Keep polling and finite reads off the main thread."""

    def __init__(self, parent, action):
        super().__init__(parent)
        self.action = action
        self.error = None
        self.result = None

    def run(self):
        try:
            self.result = self.action()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


def message(text, name=""):
    widget = W.QLabel(text)
    widget.setTextFormat(C.Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(name in {"readout", "muted"})
    return widget


class HardwareCheck(W.QDialog):
    settling = C.pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Spectral Lab v{__version__}  /  USB-4431 hardware check")
        self.resize(1040, 675)
        self.setMinimumSize(925, 610)
        self.job = self.passed = self.record = None
        self.replay = self.unsaved = False
        self.settling.connect(self.show_countdown)
        self.log = []
        root = W.QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(12)
        header = W.QHBoxLayout()
        header.addWidget(message("USB-4431   /   Hardware check", "brand"))
        header.addStretch()
        header.addWidget(message("INPUT ONLY    /    IEPE OFF", "badge"))
        root.addLayout(header)
        body = W.QHBoxLayout()
        root.addLayout(body, 1)
        actions = W.QFrame()
        actions.setObjectName("panel")
        actions.setFixedWidth(284)
        body.addWidget(actions)
        column = W.QVBoxLayout(actions)
        column.setSpacing(11)
        column.setContentsMargins(15, 15, 15, 15)
        column.addWidget(message("01     FIND YOUR DEVICE", "tag"))
        self.selector = W.QComboBox()
        self.selector.currentIndexChanged.connect(self.invalidate)
        column.addWidget(self.selector)
        self.scan = W.QPushButton("Scan again")
        self.scan.clicked.connect(self.refresh)
        column.addWidget(self.scan)
        column.addWidget(message("02     CHECK THE CONNECTION", "tag"))
        column.addWidget(message("Leave USB connected. Unplug every BNC cable, including AO. "
                                 "Close NI MAX test panels and other DAQ tasks.", "muted"))
        self.empty = W.QCheckBox("All BNCs are empty and DAQ is idle")
        self.empty.toggled.connect(self.invalidate)
        column.addWidget(self.empty)
        self.test = W.QPushButton("Run self-test")
        self.test.clicked.connect(self.self_test)
        column.addWidget(self.test)
        column.addWidget(message("03     CHECK DATA TRANSFER", "tag"))
        column.addWidget(message("AI0 – AI3     /     AC coupled     /     ±10 V\n"
                                 "12.8 kS/s per channel     /     2 s", "muted"))
        self.settle = W.QCheckBox(f"Wait {SETTLE_SECONDS} s for AC settling")
        self.settle.setChecked(True)
        self.settle.setToolTip("Wait after the driver commits the AC inputs. "
                               "Uncheck for a quick transfer test that includes startup.")
        column.addWidget(self.settle)
        self.capture = W.QPushButton("Capture 2 seconds")
        self.capture.setObjectName("primary")
        self.capture.clicked.connect(self.acquire)
        column.addWidget(self.capture)
        column.addStretch()
        self.save = W.QPushButton("Save voltage record…")
        self.save.clicked.connect(self.save_record)
        column.addWidget(self.save)
        right = W.QVBoxLayout()
        body.addLayout(right, 1)
        self.status = message("", "readout")
        right.addWidget(self.status)
        self.tabs = W.QTabWidget()
        right.addWidget(self.tabs, 1)
        self.events = W.QPlainTextEdit()
        self.events.setReadOnly(True)
        self.tabs.addTab(self.events, "Check results")
        self.plots = []
        page = W.QWidget()
        plots = W.QVBoxLayout(page)
        self.tail = W.QCheckBox("Zoom to final 100 ms")
        self.tail.toggled.connect(self.zoom_record)
        plots.addWidget(self.tail)
        for i in range(4):
            g = chart(f"AI{i}", "V", "Time" if i == 3 else "", "s" if i == 3 else "")
            if i:
                g.setXLink(self.plots[0])
            self.plots.append(g)
            plots.addWidget(g)
        self.tabs.addTab(page, "Voltage record")
        self.tabs.setTabEnabled(1, False)
        self.details = W.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlainText(environment() + "\n\nWindows hardware checks use NI-DAQmx directly."
                                  "\nPython nidaqmx and pyNastran are optional here.\n\n"
                                  "Planned channels for a later instrumented test\n\n" +
                                  "\n".join(f"{n}   {model}   /   {tip}" for n, model, tip in CHANNEL_PLAN))
        self.tabs.addTab(self.details, "Software and kit")
        bottom = W.QHBoxLayout()
        bottom.addWidget(message("An open input can float. This check only verifies data transfer.", "muted"), 1)
        self.open = W.QPushButton("Open voltage record…")
        self.open.clicked.connect(self.open_record)
        bottom.addWidget(self.open)
        copy = W.QPushButton("Copy results")
        copy.clicked.connect(lambda: W.QApplication.clipboard().setText(self.events.toPlainText()))
        bottom.addWidget(copy)
        close = W.QPushButton("Close")
        close.clicked.connect(self.reject)
        bottom.addWidget(close)
        root.addLayout(bottom)
        for btn in self.findChildren(W.QPushButton):
            btn.setAutoDefault(False)
        self.refresh()

    def invalidate(self, *_):
        self.passed = None
        self.controls()

    def controls(self):
        idle = self.job is None
        device = self.selector.currentData()
        ready = idle and device is not None
        self.selector.setEnabled(ready)
        self.empty.setEnabled(ready)
        self.scan.setEnabled(idle)
        self.open.setEnabled(idle)
        self.settle.setEnabled(ready)
        self.test.setEnabled(ready and self.empty.isChecked())
        self.capture.setEnabled(self.test.isEnabled() and self.passed == device)
        self.save.setEnabled(idle and self.record is not None and not self.replay)

    def note(self, text):
        self.log.append(text)
        self.events.setPlainText("\n\n".join(self.log))
        self.events.verticalScrollBar().setValue(self.events.verticalScrollBar().maximum())

    def execute(self, description, action, done):
        self.job = Job(self, action)
        self.done_callback = done
        self.job.finished.connect(self.finished_job)
        self.status.setText(description)
        self.tabs.setCurrentIndex(0)
        self.controls()
        self.job.start()

    def finished_job(self):
        job = self.job
        self.job = None
        job.deleteLater()
        if job.error:
            self.passed = None
            self.status.setText("Check stopped. See the driver message below.")
            self.note(job.error)
        else:
            self.done_callback(job.result)
        self.controls()

    def refresh(self):
        self.selector.clear()
        self.empty.setChecked(False)
        self.selector.setPlaceholderText("No device selected")
        self.log.clear()
        self.note(f"Spectral Lab v{__version__}   /   Scanning NI devices. No acquisition has started.")
        self.execute("Checking NI-DAQmx…", inventory, self.scanned)

    def scanned(self, result):
        version, devices = result
        self.note(f"NI-DAQmx {version}")
        for d in devices:
            self.note(f"{d.name}   {d.product}   " + ("Simulated" if d.simulated else "Configured"))
            if d.eligible:
                self.selector.addItem(f"{d.name}   /   {d.product}", d)
        if self.selector.count():
            self.selector.setCurrentIndex(0)
            self.status.setText("USB-4431 listed. Confirm the connections, then run Self-Test.")
        else:
            self.status.setText("No physical USB-4431 listed. Check USB and NI MAX, then scan again.")
            self.note(self.status.text())

    def self_test(self):
        device = self.selector.currentData()
        self.passed = None
        self.note(f"Testing {device.name}…")
        self.execute("Running NI self-test…", lambda: Driver().self_test(device), self.tested)

    def tested(self, _):
        self.passed = self.selector.currentData()
        self.note(f"{self.passed.name} passed Self-Test. Four analog inputs identified.")
        self.status.setText("Self-test passed. Capture a two-second voltage record.")

    def acquire(self):
        device = self.selector.currentData()
        if not self.empty.isChecked() or not device or self.passed != device:
            return
        settle = self.settle.isChecked()
        delay = SETTLE_SECONDS if settle else 0
        self.note(f"Preparing {device.name}   /   AI0 to AI3   /   excitation off   /   wait {delay} s")
        # Keep the last completed capture available to save even if a later read fails.
        def read():
            rate, data, start = isolated_snapshot(device, settle=settle, countdown=self.settling.emit)
            return device.name, start, rate, data, delay
        self.execute("Setting up AC inputs…" if settle else "Collecting voltage samples…",
                     read, self.display)

    def show_countdown(self, remaining):
        if self.job is not None:
            self.status.setText(f"AC settling   /   {remaining} s until capture" if remaining
                                else "Collecting voltage samples…")

    def display(self, record, *, replay=False):
        name, start, rate, data, delay = self.record = record
        self.replay, self.unsaved = replay, not replay
        seconds = np.arange(COUNT) / rate
        mode = "File replay" if replay else "Capture"
        wait = "unrecorded" if delay is None else f"{delay:g} s"
        self.note(f"{mode}   /   {name}   /   {start}\n{COUNT:,} samples per channel at "
                  f"{rate:g} samples/s   /   AC wait {wait}")
        results = ["Input   Peak (V)    RMS (V)    Last 100 ms mean (mV)    AC RMS (µV)"]
        for i, (peak, rms, mean, ac) in enumerate(voltage_summary(data, rate)):
            results.append(f"AI{i}   {peak:10.5g} {rms:10.5g} {mean*1e3:21.5g} {ac*1e6:15.5g}")
        self.note("\n".join(results))
        self.note("Peak and RMS include the entire record. AC RMS removes the final 100 ms "
                  "mean and uses only that interval. Open inputs cannot establish a noise floor.")
        for i, (g, y, color) in enumerate(zip(self.plots, data, (MINT, GOLD, BLUE, "#c49bfa"))):
            g.clear()
            trace(g, seconds, y, color)
        self.tail.setChecked(False)
        self.zoom_record(False)
        self.status.setText(f"File replay   /   {name}   /   {start}" if replay else
                            f"Received {COUNT:,} samples on each input at {rate:g} samples/s.")
        self.tabs.setTabEnabled(1, True)
        self.tabs.setTabText(1, f"{'Replay' if replay else 'Last record'} · {name}")
        self.tabs.setCurrentIndex(1)

    def zoom_record(self, tail):
        if self.record is None:
            return
        _, _, rate, data, _ = self.record
        start = COUNT - round(TAIL_SECONDS * rate) if tail else 0
        self.plots[0].setXRange(start / rate, COUNT / rate, padding=0)
        for g, y in zip(self.plots, data[:, start:]):
            lo, hi = y.min(), y.max()
            pad = max((hi - lo) * 0.08, 1e-6)
            g.setYRange(lo - pad, hi + pad, padding=0)

    def open_record(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "Replay voltage check", "",
                                                "HDF5 (*.h5 *.hdf5)")
        if not path:
            return
        try:
            record = load_snapshot(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.status.setText(f"Could not open voltage record. {exc}")
            return
        if self.unsaved and W.QMessageBox.question(
                self, "Unsaved capture", "Replace the unsaved capture with this file?",
                W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.No,
                W.QMessageBox.StandardButton.No) != W.QMessageBox.StandardButton.Yes:
            return
        self.empty.setChecked(False)
        self.passed = None
        self.display(record, replay=True)
        self.controls()

    def save_record(self):
        path, _ = W.QFileDialog.getSaveFileName(self, "Save new voltage file",
                                                "usb4431-check.h5", "HDF5 (*.h5)")
        if path:
            name, start, rate, data, delay = self.record
            try:
                save_snapshot(path, name, rate, data, started=start, settle_seconds=delay)
                self.unsaved = False
                self.status.setText("Voltage file saved. Open it in Spectral Edge.")
            except FileExistsError:
                self.status.setText("Choose a new filename. The existing record was preserved.")
            except OSError as exc:
                self.status.setText(str(exc))

    def reject(self):
        if self.job is None:
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)

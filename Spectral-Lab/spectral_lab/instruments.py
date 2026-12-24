"""Editable channel profiles. Nothing on this page accesses NI hardware."""

from pathlib import Path

from PyQt6 import QtCore as C, QtWidgets as W

from .live import AXES, COUPLINGS, SCALES, Channel, decode, encode, kit, validate

COLORS = ("#51dfc5", "#ffbb69", "#8bb8ff", "#c49bfa")


def text(value, kind=""):
    element = W.QLabel(value)
    element.setObjectName(kind)
    element.setTextFormat(C.Qt.TextFormat.PlainText)
    return element


def button(value, fn, kind=""):
    item = W.QPushButton(value)
    item.setObjectName(kind)
    item.clicked.connect(fn)
    return item


def row(*items):
    layout = W.QHBoxLayout()
    layout.setSpacing(8)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, W.QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)
    return layout


def select(values, current=None):
    item = W.QComboBox()
    item.addItems(values)
    if current is not None:
        item.setCurrentText(current)
    return item


def entry(placeholder):
    item = W.QLineEdit()
    item.setPlaceholderText(placeholder)
    item.setMaxLength(120)
    item.setMinimumWidth(45)
    return item


class Column:
    def __init__(self, grid, i):
        self.i = i
        self.enabled = W.QCheckBox(f"AI{i}")
        self.enabled.setStyleSheet(f"color:{COLORS[i]}; font-weight:bold; font-size:16px")
        self.label, self.model, self.serial = entry("Name"), entry("Sensor model"), entry("Optional")
        self.coupling = select(COUPLINGS)
        self.scale, self.sensitivity = select(SCALES.keys()), entry("Enter value")
        self.grid, self.axis, self.notes = entry("GRID"), select(AXES), entry("Tip, mount, cal date…")
        self.axis.setFixedWidth(74)
        self.output = text("", "muted")
        self.fields = [self.label, self.model, self.serial, self.coupling, self.scale,
                       self.sensitivity, self.grid, self.axis, self.notes]
        for j, item in enumerate([self.enabled, self.label, self.model, self.serial, self.coupling,
                                  self.scale, self.sensitivity, row(self.grid, self.axis),
                                  self.notes, self.output]):
            if isinstance(item, W.QLayout):
                grid.addLayout(item, j, i+1)
            else:
                grid.addWidget(item, j, i+1)
        grid.setColumnStretch(i+1, 1)
        self.enabled.toggled.connect(self.sync)
        self.coupling.currentTextChanged.connect(self.sync)
        self.scale.currentTextChanged.connect(self.sync)

    def sync(self, *_):
        enabled = self.enabled.isChecked()
        for field in self.fields:
            field.setEnabled(enabled)
        scale = self.scale.currentText()
        self.sensitivity.setEnabled(enabled and scale != "V")
        self.sensitivity.setPlaceholderText("Raw volts" if scale == "V" else "Required")
        power = "2.1 mA requested" if self.coupling.currentText() == "AC + IEPE" else "IEPE off"
        self.output.setText(f"{SCALES[scale][0]}    /    {power}" if enabled else "Excluded")
        self.output.setStyleSheet("color:#ffbb69" if enabled and power.startswith("2") else "")

    def fill(self, channel):
        for name in ("label", "model", "serial", "grid", "notes"):
            getattr(self, name).setText(getattr(channel, name))
        for name in ("axis", "scale", "coupling"):
            getattr(self, name).setCurrentText(getattr(channel, name))
        self.sensitivity.setText("" if channel.sensitivity is None else str(channel.sensitivity))
        self.enabled.setChecked(channel.enabled)
        self.sync()

    def read(self):
        scale = self.scale.currentText()
        try:
            sensitivity = None if scale == "V" else float(self.sensitivity.text())
        except ValueError:
            raise ValueError(f"Enter the AI{self.i} sensitivity in {scale} or select V.") from None
        return Channel(self.i, self.label.text().strip(), self.model.text().strip(),
                       self.serial.text().strip(), self.grid.text().strip(), self.axis.currentText(),
                       scale, sensitivity, self.coupling.currentText(), self.enabled.isChecked(),
                       self.notes.text().strip())


class Instrumentation(W.QWidget):
    def __init__(self, next_page):
        super().__init__()
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)
        layout.addLayout(row(text("Channel setup", "title"), None,
                             button("Open profile…", self.load), button("Save profile…", self.save),
                             button("Go to acquisition", next_page, "primary")))
        layout.addWidget(text("NI USB-4431    /    ±10 V    /    12.8 kS/s per input    /    "
                              "All recorded waveforms retain raw volts", "muted"))
        panel = W.QFrame()
        panel.setObjectName("panel")
        block = W.QGridLayout(panel)
        block.setContentsMargins(18, 14, 18, 14)
        block.setHorizontalSpacing(15)
        block.setVerticalSpacing(9)
        for j, title in enumerate(["RECORD", "Name", "Sensor model", "Serial number",
                                   "Coupling + power", "Sensitivity units", "Sensitivity",
                                   "GRID + direction", "Configuration", "Display"]):
            block.addWidget(text(title, "tag" if not j else "muted"), j, 0)
        self.columns = [Column(block, i) for i in range(4)]
        self.fill(kit())
        layout.addWidget(panel)
        self.info = text("Select V for unknown sensitivity. Use the calibration for the installed "
                         "hammer head and tip. GRID and direction describe the test location.", "readout")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        reminder = text("Editing never powers a sensor. IEPE requires confirmation at each hardware start. "
                        "Do not use it with a powered conditioner or a charge-mode sensor.", "muted")
        reminder.setWordWrap(True)
        layout.addWidget(reminder)
        layout.addStretch()

    def fill(self, channels):
        for col, channel in zip(self.columns, channels):
            col.fill(channel)

    def channels(self):
        return validate(tuple(col.read() for col in self.columns))

    def save(self):
        try:
            contents = encode(self.channels())
            name, _ = W.QFileDialog.getSaveFileName(self, "Save new profile", "bench.slab.json",
                                                    "Instrument profiles (*.slab.json)")
            if name:
                with Path(name).open("x", encoding="utf8") as out:
                    out.write(contents)
                self.info.setText(f"Saved {Path(name).name}. IEPE requests reset to off on load.")
        except FileExistsError:
            self.info.setText("Choose a new filename. The original profile was preserved.")
        except (OSError, ValueError) as exc:
            self.info.setText(str(exc))

    def load(self):
        name, _ = W.QFileDialog.getOpenFileName(self, "Open instrument profile", "",
                                                "Instrument profiles (*.slab.json *.json)")
        if name:
            try:
                channels = decode(Path(name).read_text(encoding="utf8"))
                self.fill(channels)
                self.info.setText(f"Loaded {Path(name).name}. All IEPE requests were turned off.")
            except (ValueError, KeyError, OSError, TypeError, OverflowError) as exc:
                self.info.setText(f"Could not load this profile. {exc}")

"""Native, offline impact workbench. Run with python -m spectral_lab."""

import sys

from PyQt6 import QtCore as C, QtGui as G, QtWidgets as W

from . import __version__
from .bench import CHANNEL_PLAN, report
from .impact import BAND_DB, MAX_HITS, TIPS, POINTS, Run
from .plots import FrequencyView, RecordView, BLUE, MINT, GOLD
from .storage import export_csv, load_run, save_run

STYLE = """
QWidget {font: 13px 'Segoe UI'; color: #dae6f5;}
QMainWindow, QDialog, QMessageBox {background: #0b1420;}
QFrame#panel, QTabWidget::pane {background: #111d2b; border: 1px solid #25374c; border-radius: 8px;}
QLabel#brand {font: bold 24px 'Segoe UI'; color: #f6fbff;}
QLabel#heading {font: 600 17px 'Segoe UI'; color: #f6fbff;}
QLabel#muted {color: #a8bcd1;}
QLabel#tag {color: #87baff; font: bold 11px 'Segoe UI'; letter-spacing: 1px;}
QLabel#badge {background: #163545; color: #73e3d3; padding: 6px 11px; border-radius: 5px; font-weight: bold;}
QLabel#readout {background: #17283b; color: #d8e5f7; padding: 8px; border-radius: 4px;}
QPushButton, QComboBox {background: #1d3046; border: 1px solid #334c66; padding: 7px 12px; border-radius: 5px; font-weight: 600;}
QPushButton:hover, QComboBox:hover {background: #294561;}
QPushButton:pressed {background: #345371;}
QPushButton#primary {background: #50ddc2; border: 1px solid #50ddc2; color: #09282a;}
QPushButton#primary:hover {background: #82f5da;}
QPushButton:disabled, QPushButton#primary:disabled {background: #1c2938; border-color: #2d3a4a; color: #7b8b9f;}
QComboBox QAbstractItemView, QPlainTextEdit {background: #101c2c; selection-background-color: #274664;}
QPlainTextEdit {font: 13px Consolas; border: 1px solid #27425b; padding: 9px;}
QTabBar::tab {background: #101c2a; padding: 10px 17px; font-weight: 600; color: #a8bcd1;}
QTabBar::tab:selected {color: #61e1ca; border-bottom: 2px solid #50ddc2;}
QTableWidget {background: #111d2b; alternate-background-color: #152437; border: none; outline: none;}
QTableWidget::item {padding-left: 5px;}
QTableWidget::item:selected {background: #23405a;}
QScrollBar:vertical {background: #132030; width: 10px;}
QScrollBar::handle:vertical {background: #45617c; min-height: 26px; border-radius: 4px;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height: 0;}
QHeaderView::section {background: #1b2c40; border: none; padding: 5px; color: #adc2da;}
QToolTip {color: #152437; background: #eff8ff;}
"""


def label(text, kind=""):
    widget = W.QLabel(text)
    widget.setObjectName(kind)
    return widget


def button(text, action, primary=False):
    widget = W.QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    widget.clicked.connect(action)
    return widget


def row(*children):
    layout = W.QHBoxLayout()
    for child in children:
        if child is None:
            layout.addStretch()
        else:
            layout.addWidget(child)
    return layout


class Beam(W.QWidget):
    """Show the force and two accelerometer locations on the virtual article."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(62)

    def paintEvent(self, event):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.RenderHint.Antialiasing)
        w = self.width() - 22
        p.setPen(G.QPen(G.QColor("#6984a1"), 3))
        p.drawLine(11, 31, 11+w, 31)
        p.setBrush(G.QColor("#6984a1"))
        p.setPen(C.Qt.PenStyle.NoPen)
        for x in (11, w + 11):
            p.drawPolygon(G.QPolygon([C.QPoint(x-7, 44), C.QPoint(x, 33), C.QPoint(x+7, 44)]))
        for (channel, grid, _, fraction), color in zip(POINTS, (BLUE, MINT, GOLD)):
            x = 11 + round(fraction*w)
            p.setPen(G.QColor(color))
            p.drawText(x-24, 0, 48, 18, C.Qt.AlignmentFlag.AlignCenter, channel)
            p.drawText(x-24, 40, 48, 18, C.Qt.AlignmentFlag.AlignCenter, str(grid))
            p.setBrush(G.QColor(color))
            if channel == "AI0":
                p.drawLine(x, 19, x, 29)
                p.drawPolygon(G.QPolygon([C.QPoint(x-4, 24), C.QPoint(x, 31), C.QPoint(x+4, 24)]))
            else:
                p.drawRoundedRect(x-5, 23, 10, 9, 2, 2)
        p.end()


class Workbench(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Spectral Lab  •  {__version__}  |  Impact testing")
        self.setMinimumSize(1040, 670)
        area = self.screen().availableGeometry()
        self.resize(min(1350, area.width() - 34), min(810, area.height() - 50))
        self.setStyleSheet(STYLE)
        self.run = Run()
        for double in (False, False, True, False, False, False):
            self.run.add(double)
        self.dirty = False
        central = W.QWidget()
        self.setCentralWidget(central)
        layout = W.QVBoxLayout(central)
        layout.setContentsMargins(18, 12, 18, 10)
        layout.setSpacing(12)
        self.save_button = button("Save run…", self.save)
        self.csv_button = button("Export FRF…", self.export)
        layout.addLayout(row(label('Spectral <span style="color:#50ddc2">Lab</span>', "brand"),
                             label(" SIMULATION  /  OUTPUT OFF ", "badge"), None,
                             button("Hardware check", self.hardware), button("Open run…", self.open_file),
                             self.save_button, self.csv_button))
        body = W.QHBoxLayout()
        body.setSpacing(14)
        layout.addLayout(body, 1)
        sidebar = W.QFrame()
        sidebar.setObjectName("panel")
        sidebar.setFixedWidth(298)
        body.addWidget(sidebar)
        setup = W.QVBoxLayout(sidebar)
        setup.setContentsMargins(14, 13, 14, 12)
        setup.setSpacing(9)
        setup.addWidget(label("IMPACT SETUP", "tag"))
        setup.addWidget(label("Simply supported beam", "heading"))
        setup.addWidget(Beam())
        setup.addWidget(label("AI0   Force    /    AI1 + AI2   Response", "muted"))
        setup.addWidget(label("12.8 kHz    ·    2.0 s    ·    50 ms pretrigger", "muted"))
        setup.addSpacing(4)
        self.tip = W.QComboBox()
        self.tip.addItems(list(TIPS))
        self.tip.setCurrentText(self.run.tip)
        self.tip.currentTextChanged.connect(self.change_tip)
        setup.addLayout(row(label("Virtual tip"), None, self.tip))
        self.tip.setToolTip("Each tip starts a separate run.")
        self.add_button = button("+  Add hit", lambda: self.add(False), True)
        self.double_button = button("Double hit", lambda: self.add(True))
        self.double_button.setToolTip("Simulate a second contact 11 ms after impact.")
        setup.addLayout(row(self.add_button, self.double_button))
        setup.addSpacing(6)
        self.count = label("", "heading")
        setup.addLayout(row(self.count, None, button("New run", self.new)))
        self.table = W.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Use", "Peak N", "Review"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setDefaultAlignment(
            C.Qt.AlignmentFlag.AlignLeft | C.Qt.AlignmentFlag.AlignVCenter)
        self.table.setColumnWidth(0, 64)
        self.table.setColumnWidth(1, 69)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(W.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemChanged.connect(self.toggle)
        self.table.currentCellChanged.connect(self.selected)
        self.table.setMinimumHeight(95)
        setup.addWidget(self.table, 1)
        setup.addWidget(label("Check clean hits to include in H1.", "muted"))

        analysis = W.QVBoxLayout()
        body.addLayout(analysis, 1)
        self.status = label("", "muted")
        analysis.addLayout(row(label("Impact analysis", "heading"), None,
                               label(f'<span style="color:{MINT}">━  AI1  /  102+Z</span>'),
                               label(f' &nbsp; <span style="color:{GOLD}">━  AI2  /  103+Z</span>'),
                               button("Reset view", self.reset_view)))
        self.views = W.QTabWidget()
        self.frf, self.record = FrequencyView(), RecordView()
        self.views.addTab(self.frf, "Accelerance  /  H1")
        self.views.addTab(self.record, "Impact record")
        analysis.addWidget(self.views, 1)
        layout.addLayout(row(self.status, None, label("Scroll to zoom   ·   Drag to pan", "muted")))
        self.refresh(0)

    def refresh(self, index):
        with C.QSignalBlocker(self.table):
            self.table.setRowCount(len(self.run.hits))
            for i, hit in enumerate(self.run.hits):
                status = hit.issue or ("Included" if hit.included else "Excluded")
                items = [W.QTableWidgetItem(f"{i+1:02d}"),
                         W.QTableWidgetItem(f"{abs(hit.data[0]).max():.1f}"),
                         W.QTableWidgetItem(status)]
                if not hit.issue:
                    items[0].setCheckState(C.Qt.CheckState.Checked if hit.included
                                           else C.Qt.CheckState.Unchecked)
                items[2].setForeground(G.QColor(MINT if hit.included else GOLD))
                for col, item in enumerate(items):
                    self.table.setItem(i, col, item)
            if self.run.hits:
                self.table.setCurrentCell(index, 0)
                self.table.scrollToItem(self.table.item(index, 0))
        self.selected()
        result = self.run.estimate()
        n = result.count if result else 0
        self.count.setText(f"{n} of {len(self.run.hits)} used")
        self.frf.display(result)
        self.csv_button.setEnabled(n > 0)
        self.save_button.setEnabled(bool(self.run.hits))
        self.add_button.setEnabled(len(self.run.hits) < MAX_HITS)
        self.double_button.setEnabled(self.add_button.isEnabled())
        if n < 2:
            note = "Coherence needs at least two included hits."
        else:
            below = result.frequency[result.force_db < BAND_DB]
            edge = f"{below[0]:g} Hz" if len(below) else "beyond range"
            note = f"First force drop below {BAND_DB:g} dB at {edge}   •   Weak bins hidden"
        self.status.setText(f"{'Unsaved   •   ' if self.dirty else ''}Δf  0.5 Hz   •   {note}")

    def selected(self, *_):
        index = self.table.currentRow()
        self.record.display(index, self.run.hits[index] if index >= 0 else None)

    def toggle(self, item):
        if item.column() == 0 and not self.run.hits[item.row()].issue:
            index = item.row()
            self.run.hits[index].included = item.checkState() == C.Qt.CheckState.Checked
            self.dirty = True
            self.refresh(index)

    def add(self, double):
        self.run.add(double)
        self.dirty = True
        self.refresh(len(self.run.hits)-1)
        if double:
            self.views.setCurrentWidget(self.record)

    def reset_view(self):
        self.views.currentWidget().reset()

    def can_replace(self):
        if not self.dirty:
            return True
        answer = W.QMessageBox.question(
            self, "Unsaved run", "Discard the current unsaved impacts and review choices?",
            W.QMessageBox.StandardButton.Discard | W.QMessageBox.StandardButton.Cancel,
            W.QMessageBox.StandardButton.Cancel)
        return answer == W.QMessageBox.StandardButton.Discard

    def closeEvent(self, event):
        if not self.can_replace():
            event.ignore()

    def change_tip(self, tip):
        if not self.can_replace():
            with C.QSignalBlocker(self.tip):
                self.tip.setCurrentText(self.run.tip)
            return
        self.run = Run(tip)
        self.dirty = False
        self.refresh(0)

    def new(self):
        self.change_tip(self.run.tip)

    def open_file(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "Replay simulation", "", "Run (*.h5 *.hdf5)")
        if path and self.can_replace():
            try:
                self.run = load_run(path)
            except Exception as exc:
                W.QMessageBox.warning(self, "Cannot open run", str(exc))
                return
            self.dirty = False
            with C.QSignalBlocker(self.tip):
                self.tip.setCurrentText(self.run.tip)
            self.refresh(0)

    def write(self, function, extension):
        dialog = W.QFileDialog(self, "Save simulated data", f"beam-{self.run.tip.lower()}.{extension}")
        dialog.setAcceptMode(W.QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix(extension)
        dialog.setNameFilter(f"Spectral Lab (*.{extension})")
        if dialog.exec():
            try:
                function(dialog.selectedFiles()[0], self.run)
                return True
            except Exception as exc:
                W.QMessageBox.warning(self, "Could not save", str(exc))
        return False

    def save(self):
        if self.write(save_run, "h5"):
            self.dirty = False
            self.refresh(self.table.currentRow())

    def export(self):
        self.write(export_csv, "csv")

    def hardware(self):
        dialog = W.QDialog(self)
        dialog.setWindowTitle("Hardware check  /  Read only")
        dialog.resize(675, 510)
        layout = W.QVBoxLayout(dialog)
        layout.addWidget(label("NI USB-4431   /   Planned channels", "heading"))
        for name, model, note in CHANNEL_PLAN:
            layout.addWidget(label(f"{name}    •    {model}    /    {note}"))
        output = W.QPlainTextEdit()
        output.setReadOnly(True)
        output.setPlainText(report())
        layout.addWidget(output)
        layout.addWidget(button("Close", dialog.accept))
        dialog.exec()


def main():
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Workbench()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

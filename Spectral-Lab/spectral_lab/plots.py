"""Linked frequency plots and individual impact review."""

import numpy as np
from PyQt6 import QtWidgets as W
from PyQt6.QtCore import Qt
import pyqtgraph as pg

from .impact import BAND_DB, RATE, PRE, SAMPLES

MINT, GOLD, BLUE = "#4ce0c3", "#ffb869", "#86afff"
COLORS = (MINT, GOLD)
BG = "#111d2b"


def chart(label, units="", x="", x_unit=""):
    graph = pg.PlotWidget(background=BG)
    graph.setMinimumSize(180, 80)
    graph.setMenuEnabled(False)
    graph.hideButtons()
    graph.showGrid(x=True, y=True, alpha=0.19)
    graph.setMouseEnabled(x=True, y=False)
    graph.getAxis("left").setWidth(87)
    for axis in ("left", "bottom"):
        ax = graph.getAxis(axis)
        ax.setPen("#384d63")
        ax.setTextPen("#b6c8dc")
        ax.enableAutoSIPrefix(False)
    graph.setLabel("left", label, units=units, color="#c8d7e8")
    if x:
        graph.setLabel("bottom", x, units=x_unit, color="#c8d7e8")
    else:
        graph.getAxis("bottom").setStyle(showValues=False)
    return graph


def trace(graph, x, y, color):
    graph.plot(x, y, pen=pg.mkPen(color, width=1.5), connect="finite",
               antialias=True)


class FrequencyView(W.QWidget):
    def __init__(self):
        super().__init__()
        self.mag = chart("H1", "g/N")
        self.mag.setLogMode(x=False, y=True)
        self.phase = chart("Phase", "°")
        self.coh = chart("Coherence", x="Frequency", x_unit="Hz")
        self.phase.setYRange(-230, 230, padding=0)
        self.phase.getAxis("left").setTicks([[(n, str(n)) for n in (-180, 0, 180)]])
        self.coh.setYRange(-0.16, 1.16, padding=0)
        self.coh.getAxis("left").setTicks([[(n, str(n)) for n in (0, 0.5, 1)]])
        self.mag.setYRange(-3.5, 1.2, padding=0)
        self.plots = (self.mag, self.phase, self.coh)
        self.lines = []
        self.result = None
        self.cursor = 288.0
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 10, 8)
        for graph, weight in zip(self.plots, (6, 3, 3)):
            layout.addWidget(graph, weight)
            if graph is not self.mag:
                graph.setXLink(self.mag)
            graph.setLimits(xMin=0, xMax=RATE / 2)
            graph.scene().sigMouseMoved.connect(
                lambda pos, g=graph: self.mouse(g, pos))
        self.info = W.QLabel()
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setObjectName("readout")
        layout.addWidget(self.info)
        self.reset()

    def reset(self):
        self.mag.setXRange(0, 1000, padding=0)

    def mouse(self, graph, pos):
        if graph.getViewBox().sceneBoundingRect().contains(pos):
            self.cursor = graph.getViewBox().mapSceneToView(pos).x()
            self.readout()

    def readout(self):
        r = self.result
        if r is None:
            self.info.setText("Include a clean hit to estimate H1. Coherence needs at least two.")
            return
        i = int(np.clip(round(self.cursor / r.frequency[1]), 0, len(r.frequency) - 1))
        for line in self.lines:
            line.setValue(r.frequency[i])
        values = [f"{r.frequency[i]:.1f} Hz"]
        if not np.isfinite(r.h1[0, i]):
            values.append("DC or insufficient force at this frequency")
        else:
            for j, color in enumerate(COLORS):
                h, c = r.h1[j, i], r.coherence[j, i]
                coh = f"{c:.3f}" if np.isfinite(c) else "—"
                values.append(f'<span style="color:{color}">AI{j+1}</span>  '
                              f'{abs(h):.3g} g/N  ·  {np.angle(h, deg=True):.0f}°  ·  γ² {coh}')
        self.info.setText(" &nbsp; | &nbsp; ".join(values))

    def display(self, result):
        self.result = result
        self.lines.clear()
        for graph in self.plots:
            graph.clear()
            line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#7088a3", width=1))
            graph.addItem(line, ignoreBounds=True)
            self.lines.append(line)
        if result is not None:
            f = result.frequency
            for j, color in enumerate(COLORS):
                z = result.h1[j]
                trace(self.mag, f, abs(z), color)
                phase = np.angle(z, deg=True)
                # Break wrapped phase at the branch cut.
                phase[1:][np.abs(np.diff(phase)) > 180] = np.nan
                trace(self.phase, f, phase, color)
                if result.count >= 2:
                    trace(self.coh, f, result.coherence[j], color)
        self.readout()


class RecordView(W.QWidget):
    def __init__(self):
        super().__init__()
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 10, 8)
        self.force = chart("Force", "N", "Time", "ms")
        self.response = chart("Response", "g", "Time", "s")
        self.spectrum = chart("Force", "dB rel.", "Frequency", "Hz")
        self.spectrum.setYRange(-60, 4, padding=0)
        self.note = W.QLabel()
        self.note.setObjectName("readout")
        for graph in (self.force, self.response, self.spectrum):
            layout.addWidget(graph, 1)
        layout.addWidget(self.note)
        self.reset()

    def reset(self):
        self.force.setXRange(-2, 18, padding=0)
        self.response.setXRange(-PRE/RATE, 0.5, padding=0)
        self.spectrum.setXRange(0, 3000, padding=0)

    def display(self, row, hit):
        for graph in (self.force, self.response, self.spectrum):
            graph.clear()
        if hit is None:
            self.note.setText("Select an impact to inspect its force and responses.")
            return
        t = (np.arange(SAMPLES) - PRE) / RATE
        x = hit.data[0]
        trace(self.force, 1000*t, x, BLUE)
        for y, color in zip(hit.data[1:], COLORS):
            trace(self.response, t, y, color)
        force = abs(np.fft.rfft(x))
        db = 20*np.log10(np.maximum(force, 1e-12) / max(force[1:].max(), 1e-12))
        trace(self.spectrum, np.fft.rfftfreq(len(x), 1/RATE), db, BLUE)
        self.spectrum.addLine(y=BAND_DB, pen=pg.mkPen(GOLD, width=1))
        status = hit.issue or ("Included" if hit.included else "Excluded")
        self.note.setText(f"Hit {row+1:02d}   /   {status}     •     Peak {abs(x).max():.1f} N"
                          f"     •     Orange line at {BAND_DB:g} dB relative to peak force spectrum")

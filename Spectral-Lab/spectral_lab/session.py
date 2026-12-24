"""Stream processing, independent of GUI refresh. The writer sees every block."""

from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Event
import time

import numpy as np
from PyQt6 import QtCore as C

from .capture import RATE, SETTLE_SECONDS
from .impact_review import Rules, assess
from .live import BLOCK, Monitor, demo
from .ni_stream import messages, UNCERTAIN
from .recording import Recorder, Replay


@dataclass(frozen=True)
class Frame:
    channels: tuple
    rate: float
    total: int
    raw: np.ndarray
    rail: np.ndarray
    hit: object
    counts: tuple
    saved: int
    source: str
    missing: tuple
    quality: object = None
    accepted: int = 0


def frame(monitor, source, saved=0, missing=(), quality=None, accepted=0):
    return Frame(monitor.channels, monitor.rate, monitor.total, monitor.recent().copy(),
                 monitor.rail.copy(), monitor.last_hit, (monitor.hits, monitor.doubles),
                 saved, source, tuple(missing), quality, accepted)


class Session(C.QThread):
    status = C.pyqtSignal(str)
    recording = C.pyqtSignal(str)

    def __init__(self, source, channels, trigger, *, device=None, confirmed=(),
                 replay=None, path=None, tip="Medium", rules=Rules()):
        super().__init__()
        self.source, self.channels, self.trigger = source, channels, trigger
        self.device, self.confirmed = device, confirmed
        self.iepe_off = ()
        self.replay, self.tip = replay, tip
        self.halt = Event()
        self.destination = path
        self.latest = self.recorder = self.error = None
        self.missing = []
        self.description = source
        self.started = None
        self.rules, self.quality, self.accepted = rules, None, 0

    def timed(self, blocks, rate):
        deadline = time.monotonic()
        for i, raw in blocks:
            if self.halt.wait(max(0., deadline - time.monotonic())):
                return
            yield i, raw
            deadline += raw.shape[1] / rate

    def simulation(self):
        i = 0
        while not self.halt.is_set():
            sample = demo(i, self.tip)
            for pos in range(0, sample.shape[1], BLOCK):
                yield i * sample.shape[1] + pos, sample[:, pos:pos+BLOCK]
            i += 1

    def begin(self, rate, started):
        self.started = started
        self.monitor = Monitor(self.channels, rate, self.trigger)
        self.status.emit(f"{self.description}   /   {rate:,.2f} samples/s per input")

    def consume(self, i, raw):
        if self.destination and self.recorder is None:
            name = self.device.name if self.device else "Virtual beam"
            wait = bool(self.device) and any(not c.enabled or c.coupling != "DC" for c in self.channels)
            self.recorder = Recorder(self.destination, self.channels, self.monitor.rate,
                                     self.source, name, self.monitor.trigger, i, self.started,
                                     tip=self.tip if self.source == "Simulation" else "",
                                     serial=f"{self.device.serial:X}" if self.device else "",
                                     wait=SETTLE_SECONDS if wait else 0, rules=self.rules)
            self.recording.emit(str(self.destination))
        events = self.monitor.push(i, raw)
        if self.recorder:
            self.recorder.append(i, raw, events)
        for event in events:
            self.quality = assess(event, self.monitor.rate, self.channels, self.rules)
            self.accepted += int(self.quality.accepted)
        self.latest = frame(self.monitor, self.description,
                            self.recorder.count if self.recorder else 0, self.missing,
                            self.quality, self.accepted)

    def run(self):
        try:
            if self.source == "USB-4431":
                modes = tuple(c.coupling if c.enabled else "AC" for c in self.channels)
                reader = messages(self.device, modes, self.confirmed, self.halt)
                try:
                    for tag, value in reader:
                        if tag == "ready":
                            self.begin(*value)
                        elif tag == "block":
                            i, data = value
                            self.consume(i, np.frombuffer(data, dtype=np.float64).reshape(4, BLOCK))
                        elif tag == "status":
                            self.status.emit(value)
                        elif tag == "unavailable":
                            self.missing.append(value)
                        elif tag == "iepe_off" and self.confirmed and value == self.confirmed:
                            self.iepe_off = value
                        else:
                            raise RuntimeError("Unexpected NI stream message.")
                    if self.confirmed and not self.iepe_off:
                        raise RuntimeError(UNCERTAIN)
                finally:
                    reader.close()
            elif self.source == "Simulation":
                self.begin(RATE, datetime.now(timezone.utc).isoformat())
                for i, raw in self.timed(self.simulation(), RATE):
                    self.consume(i, raw)
            elif self.source == "Replay" and not self.destination:
                clip = Replay(self.replay)
                try:
                    self.description = "Replay / " + clip.source
                    self.channels = clip.channels
                    if clip.bare:
                        self.trigger = None
                    self.begin(clip.rate, None)
                    for i, raw in self.timed(clip.blocks(), clip.rate):
                        self.consume(i, raw)
                finally:
                    clip.close()
            else:
                raise ValueError("Select a valid source. Replay is read-only.")
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
            if UNCERTAIN in self.error:
                self.iepe_off = ()
            elif self.confirmed and not self.iepe_off:
                self.error += " " + UNCERTAIN
        finally:
            if self.recorder:
                try:
                    self.recorder.file.attrs["diagnostics_unavailable"] = ", ".join(self.missing)
                    self.recorder.file.attrs["near_limit"] = ", ".join(
                        c.key for c in self.channels if c.enabled and self.monitor.rail[c.index])
                    self.recorder.close(self.error is None)
                except Exception as exc:
                    self.recorder.file.close()
                    self.error = (self.error or "") + f" File finalization failed. {exc}"

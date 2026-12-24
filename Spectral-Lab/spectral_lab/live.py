"""Channel configuration and sample-indexed analysis shared by all sources."""

from dataclasses import asdict, dataclass, replace
import json
import math

import numpy as np

from .capture import RATE
from .impact import simulate

BLOCK = RATE // 10
RANGE = 10.0
# Engineering value per volt is numerator / sensitivity.
SCALES = {"V": ("V", 1.), "mV/N": ("N", 1000.), "mV/lbf": ("N", 4448.2216152605),
          "mV/g": ("g", 1000.), "mV/(m/s²)": ("m/s²", 1000.)}
COUPLINGS = ("AC", "DC", "AC + IEPE")
AXES = ("+Z", "-Z", "+X", "-X", "+Y", "-Y")
SCHEMA = "spectral-lab/instrumentation/1"


@dataclass(frozen=True)
class Channel:
    index: int
    label: str
    model: str = ""
    serial: str = ""
    grid: str = ""
    axis: str = "+Z"
    scale: str = "V"
    sensitivity: float | None = None
    coupling: str = "AC"
    enabled: bool = True
    notes: str = ""

    @property
    def key(self):
        return f"AI{self.index}"

    @property
    def powered(self):
        return self.enabled and self.coupling == "AC + IEPE"

    @property
    def units(self):
        return SCALES[self.scale][0]

    @property
    def factor(self):
        return 1. if self.scale == "V" else SCALES[self.scale][1] / self.sensitivity


def kit():
    return (Channel(0, "Hammer", "PCB 086B02"), Channel(1, "Response 1", "PCB 303A03"),
            Channel(2, "Response 2", "PCB 302A07", enabled=False),
            Channel(3, "Spare", enabled=False))


def validate(channels):
    if len(channels) != 4 or not any(c.enabled for c in channels):
        raise ValueError("Enable at least one input.")
    for i, c in enumerate(channels):
        if type(c.index) is not int or c.index != i or type(c.enabled) is not bool:
            raise ValueError("The channel map must be AI0 through AI3 in order.")
        for field in (c.label, c.model, c.serial, c.grid, c.axis, c.coupling, c.scale, c.notes):
            if not isinstance(field, str) or len(field) > 120 or not all(x.isprintable() for x in field):
                raise ValueError(f"AI{i} contains invalid text.")
        if not c.label.strip() or c.axis not in AXES or c.coupling not in COUPLINGS:
            raise ValueError(f"Check AI{i} name, axis and coupling.")
        if c.grid and (not c.grid.isascii() or not c.grid.isdigit() or int(c.grid) <= 0):
            raise ValueError(f"AI{i} needs a positive GRID number or a blank field.")
        if c.scale not in SCALES or (c.scale == "V" and c.sensitivity is not None):
            raise ValueError(f"Check scaling on AI{i}.")
        if c.scale != "V" and (type(c.sensitivity) not in (int, float) or
                               not 1e-9 <= c.sensitivity <= 1e12):
            raise ValueError(f"Enter a positive AI{i} sensitivity or choose V.")
        if c.powered and not c.model.strip():
            raise ValueError(f"Identify the sensor on AI{i} before selecting IEPE.")
    return tuple(channels)


def encode(channels):
    return json.dumps({"schema": SCHEMA, "channels": [asdict(c) for c in validate(channels)]},
                      indent=2, allow_nan=False)


def decode(text, *, disarm=True):
    obj = json.loads(text)
    if not isinstance(obj, dict) or obj.get("schema") != SCHEMA:
        raise ValueError("Choose a Spectral Lab instrumentation profile.")
    channels = validate(tuple(Channel(**fields) for fields in obj["channels"]))
    if disarm:
        return tuple(replace(c, coupling="AC") if c.coupling == "AC + IEPE" else c
                     for c in channels)
    return channels


def demo(index, tip):
    """Synthetic volts only. Gains here do not describe any physical sensor."""
    hit = simulate(tip, index, double=index % 4 == 2)
    v = hit.data * np.array([[.025], [.01], [.01]])
    v[0] += np.random.default_rng(index).normal(0, 50e-6, v.shape[1])
    t = np.arange(v.shape[1]) / RATE
    delay = RATE * 6 // 5
    before = np.zeros((3, delay))
    if index:
        prior = simulate(tip, index-1, double=(index-1) % 4 == 2)
        before[1:] = prior.data[1:, -delay:] * .01
    before[0] = np.random.default_rng(1000+index).normal(0, 50e-6, delay)
    return np.vstack((np.hstack((before, v[:, :-delay])), .05 * np.sin(2 * np.pi * 250 * t)))


def spectrum(y, rate, resolution, averages, density):
    """One-sided Hann spectrum. Average power over up to N half-overlapped frames."""
    n = round(rate / resolution)
    if len(y) < n:
        return None
    count = min(averages, 1 + (len(y) - n) // (n // 2))
    frames = np.lib.stride_tricks.sliding_window_view(y[::-1], n)[::n // 2][:count, ::-1]
    window = np.hanning(n + 1)[:-1]
    fft = np.fft.rfft((frames - frames.mean(axis=1, keepdims=True)) * window, axis=1)
    power = np.mean(abs(fft)**2, axis=0)
    power[1:(n+1)//2] *= 2
    if density:
        values = power / (rate * np.sum(window**2))
    else:
        values = np.sqrt(power) / window.sum()  # RMS per bin for a bin-centred sine
    return np.fft.rfftfreq(n, 1 / rate), values, count


@dataclass(frozen=True)
class Trigger:
    threshold: float = .1  # absolute input volts
    pre_ms: int = 50
    hold_ms: int = 500

    def __post_init__(self):
        if not (0 < self.threshold <= RANGE and 1 <= self.pre_ms <= 200
                and 100 <= self.hold_ms <= 5000):
            raise ValueError("Invalid AI0 trigger settings.")


@dataclass(frozen=True)
class HitEvent:
    sample: int
    double: bool
    pre: int
    raw: np.ndarray


class Monitor:
    """Bounded time history. Trigger coordinates stay on the DAQ sample clock."""

    def __init__(self, channels, rate, trigger=None):
        self.channels = validate(channels)
        self.rate = rate
        self.trigger = trigger if channels[0].enabled else None
        self.factors = np.array([c.factor for c in self.channels])[:, None]
        self.buf = np.zeros((4, math.ceil(rate * 5)))
        self.size = self.total = self.hits = self.doubles = 0
        self.incomplete = 0
        self.last_hit = self.pending = None
        self.armed, self.ready_at = False, 0
        self.rail = np.zeros(4, dtype=bool)

    def recent(self, seconds=5):
        n = min(self.size, round(seconds * self.rate))
        return self.buf[:, :self.size][:, -n:]

    def push(self, start, raw):
        if start != self.total:
            raise ValueError(f"Missing samples. Expected {self.total}, received {start}.")
        if raw.ndim != 2 or raw.shape[0] != 4 or not 0 < raw.shape[1] <= BLOCK or not np.isfinite(raw).all():
            raise ValueError("Invalid voltage block.")
        n = raw.shape[1]
        self.rail |= np.max(abs(raw), axis=1) >= .99 * RANGE
        shift = max(0, self.size + n - self.buf.shape[1])
        if shift:
            self.buf[:, :-shift] = self.buf[:, shift:]
        self.size += n - shift
        self.buf[:, self.size-n:self.size] = raw
        self.total += n
        if not self.trigger:
            return []
        events = []
        pre = round(self.trigger.pre_ms * self.rate / 1000)
        post = round(.1 * self.rate)
        hold = round(self.trigger.hold_ms * self.rate / 1000)
        # Hysteresis avoids counting multiple samples of one force pulse as contacts.
        for offset, value in enumerate(abs(raw[0])):
            pos = start + offset
            if self.pending is not None and pos >= self.pending[0] + post - 1:
                at, double = self.pending
                i = at - pre - (self.total - self.size)
                self.last_hit = HitEvent(at, double, pre, self.buf[:, i:i+pre+post].copy())
                self.hits += 1
                self.doubles += int(double)
                events.append(self.last_hit)
                self.pending = None
            if value <= .4 * self.trigger.threshold:
                self.armed = True
            elif self.armed and value >= self.trigger.threshold:
                self.armed = False
                if self.pending is not None:
                    if pos - self.pending[0] >= round(.002 * self.rate):
                        self.pending = (self.pending[0], True)
                elif pos >= max(pre, self.ready_at):
                    self.pending = (pos, False)
                    self.ready_at = pos + hold
                elif pos < pre:
                    self.incomplete += 1
        return events

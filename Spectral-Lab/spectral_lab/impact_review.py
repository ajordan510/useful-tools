"""Hammer quality checks on raw, sample-aligned voltage records. No DAQ calls."""

from dataclasses import asdict, dataclass, replace
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from . import __version__
from .live import RANGE, HitEvent, Monitor, Trigger
from .recording import Replay

SCHEMA = "spectral-lab/impact-review/1"


@dataclass(frozen=True)
class Rules:
    minimum_v: float = .2
    secondary_pct: float = 10.
    bandwidth_hz: int = 500

    def __post_init__(self):
        if (not all(type(v) in (float, int) for v in (self.minimum_v, self.secondary_pct))
                or type(self.bandwidth_hz) is not int or not 0 <= self.minimum_v <= RANGE
                or not 1 <= self.secondary_pct <= 100 or not 0 <= self.bandwidth_hz <= 6400):
            raise ValueError("Check the peak, secondary contact and bandwidth limits.")


def relative_spectrum(volts, pre, rate):
    """Rectangular window, pretrigger mean removed, normalized to the strongest AC bin."""
    mag = abs(np.fft.rfft(volts - volts[:pre].mean()))[1:]
    hz = np.fft.rfftfreq(len(volts), 1 / rate)[1:]
    if not mag.max():
        return hz, np.full_like(hz, -120.)
    return hz, 20 * np.log10(np.maximum(mag / mag.max(), 1e-6))


def crossing(hz, db, level=-10.):
    """First loss of continuous excitation. None means still above at the last bin."""
    below = np.flatnonzero(db <= level)
    if not len(below):
        return None
    i = below[0]
    if i == 0:
        return 0.
    fraction = (level - db[i-1]) / (db[i] - db[i-1])
    return float(hz[i-1] + fraction * (hz[i] - hz[i-1]))


def pulse_width(y, peak):
    """Interpolated full width at half maximum of a single rectified lobe, in samples."""
    half = y[peak] / 2
    left = np.flatnonzero(y[:peak] < half)
    right = np.flatnonzero(y[peak:] < half)
    if not len(left) or not len(right):
        return None
    a, b = left[-1], peak + right[0]
    start = a + (half - y[a]) / (y[a+1] - y[a])
    end = b - (half - y[b]) / (y[b-1] - y[b])
    return float(end - start)


@dataclass(frozen=True)
class Strike:
    event: HitEvent
    peak: int
    secondary: int | None
    width_ms: float | None
    noise_v: float
    peak_v: float
    ratio_pct: float
    hz: np.ndarray
    db: np.ndarray
    band: float | None
    faults: tuple
    warnings: tuple
    override: bool | None = None

    @property
    def reasons(self):
        return self.faults + self.warnings

    @property
    def accepted(self):
        return not self.faults and (not self.warnings if self.override is None else self.override)

    def decide(self, state):
        if state is not None and type(state) is not bool:
            raise ValueError("Use accept, reject or automatic.")
        if state and self.faults:
            raise ValueError("A range or invalid pulse fault requires another strike.")
        return replace(self, override=state)


def assess(event, rate, channels, rules=Rules()):
    """Identify contacts in either polarity independently of acquisition's trigger flags."""
    raw, pre = event.raw, event.pre
    volts = raw[0]
    if (pre < 2 or len(volts) != pre + round(.1 * rate) or not np.isfinite(raw).all()):
        raise ValueError("Incomplete or invalid impact window.")
    # Keep the leading edge of the impact out of the noise estimate.
    quiet = volts[:pre - min(pre // 2, round(.002 * rate))]
    noise = float(quiet.std())
    y = abs(volts - quiet.mean())
    # Separate lobes only after a quiet interval. Use the FIRST pulse even if a
    # rebound is larger. The second contact need not cross the trigger voltage.
    separation = round(.002 * rate)
    seed = y[pre:pre+separation].max()
    # Scale release to the pulse. A low trigger can be below the AC recovery tail.
    release = max(3 * noise, .008 * seed, .001)
    active = np.flatnonzero(y[pre:] > release) + pre
    groups = np.split(active, np.flatnonzero(np.diff(active) > round(.0002 * rate)) + 1)
    first = groups[0]
    peak = int(first[y[first].argmax()]) if first.size else pre
    strength = float(y[peak])
    width = pulse_width(y, peak)
    hz, db = relative_spectrum(volts, pre, rate)
    band = crossing(hz, db)
    faults, warnings = [], []
    for ch in channels:
        if ch.enabled and abs(raw[ch.index]).max() >= .99 * RANGE:
            faults.append(ch.key + " near rail")
    if width is None or not first.size or first[0] >= pre + separation:
        faults.append("Incomplete pulse")
    elif width < 1.5:
        faults.append("Spike")
    if strength < rules.minimum_v:
        warnings.append("Weak hit")
    if strength <= 10 * noise:
        warnings.append("Low SNR")
    # A brief earlier pulse can inflate the RMS enough to hide itself.
    robust_noise = 1.4826 * np.median(abs(quiet - np.median(quiet)))
    if y[:len(quiet)].max() >= max(.1 * strength, 6 * robust_noise, .01):
        warnings.append("Pretrigger activity")

    secondary = None
    for group in groups[1:]:
        if group.size < 2:
            continue
        pos = int(group[y[group].argmax()])
        if pos - peak < separation or y[pos] < max(6 * noise, .01):
            continue
        if secondary is None or y[pos] > y[secondary]:
            secondary = pos
    ratio = 100 * float(y[secondary]) / strength if secondary is not None and strength else 0.
    if ratio >= rules.secondary_pct:
        warnings.insert(0, "Double hit")
    if rules.bandwidth_hz and band is not None and band < rules.bandwidth_hz:
        warnings.append("Narrow band")
    return Strike(event, peak, secondary, None if width is None else width * 1000 / rate,
                  noise, strength, ratio, hz, db, band, tuple(faults), tuple(warnings))


@dataclass
class Review:
    path: Path
    source: str
    channels: tuple
    rate: float
    size: int
    trigger: Trigger
    rules: Rules
    strikes: list
    fingerprint: str
    incomplete: int

    def apply(self, rules):
        self.strikes = [assess(s.event, self.rate, self.channels, rules).decide(s.override)
                        for s in self.strikes]
        self.rules = rules

    @property
    def accepted(self):
        return [s for s in self.strikes if s.accepted]

    def rows(self):
        for i, s in enumerate(self.strikes, 1):
            y = s.event.raw[0]
            yield dict(hit=i, sample=s.event.sample, time_s=s.event.sample / self.rate,
                       peak_v=s.peak_v, raw_peak_v=float(y[s.peak]),
                       width_ms=s.width_ms, noise_v=s.noise_v,
                       second_v=None if s.secondary is None else float(y[s.secondary]),
                       separation_ms=None if s.secondary is None else (s.secondary-s.peak)*1000/self.rate,
                       secondary_pct=s.ratio_pct, minus_10_db_hz=s.band, automatic=not s.reasons,
                       reasons=" / ".join(s.reasons), override=s.override, accepted=s.accepted)

    def save(self, path):
        path = Path(path)
        if path.parent.resolve() != self.path.parent.resolve() or not path.name.endswith(".review.json"):
            raise ValueError("Save a .review.json file alongside the HDF5 recording.")
        state = dict(schema=SCHEMA, version=__version__, recording=self.path.name,
                     source=self.source, sha256=self.fingerprint, rate=self.rate,
                     rules=asdict(self.rules), trigger=asdict(self.trigger), hits=list(self.rows()))
        with path.open("x", encoding="utf-8") as f:
            json.dump(state, f, indent=2, allow_nan=False)

    def export(self, path):
        rows = list(self.rows())
        if not rows or Path(path).suffix.lower() != ".csv":
            raise ValueError("Choose a new CSV filename for a review with at least one strike.")
        metadata = dict(source=self.source, sample_rate=self.rate, sha256=self.fingerprint,
                        **asdict(self.trigger), **asdict(self.rules))
        with Path(path).open("x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=[*rows[0], *metadata])
            writer.writeheader()
            for row in rows:
                writer.writerow({**row, **metadata})


def scan(path, rules=None, trigger=None):
    """Stream a complete recording through the same trigger as Acquisition, ignoring saved labels."""
    path = Path(path).resolve()
    replay = Replay(path)
    try:
        if replay.bare or not replay.channels[0].enabled:
            raise ValueError("Choose a continuous recording with the hammer on AI0.")
        if trigger is None:
            trigger = Trigger(**(json.loads(replay.file.attrs["trigger"]) or {}))
        if rules is None:
            rules = Rules(**json.loads(replay.file.attrs.get("impact_rules", "{}")))
        monitor = Monitor(replay.channels, replay.rate, trigger)
        strikes = []
        for start, raw in replay.blocks():
            for event in monitor.push(start, raw):
                strikes.append(assess(event, replay.rate, replay.channels, rules))
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        return Review(path, replay.source, replay.channels, replay.rate, replay.size,
                      trigger, rules, strikes, digest, monitor.incomplete + int(monitor.pending is not None))
    finally:
        replay.close()


def load_review(path):
    """Only restore explicit decisions, after rescoring and verifying the adjacent original."""
    path = Path(path).resolve()
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        raise ValueError("Choose a Spectral Lab impact review.")
    if Path(state["recording"]).name != state["recording"]:
        raise ValueError("The original HDF5 must be beside this review.")
    raw = (path.parent / state["recording"]).resolve()
    if raw.parent != path.parent or raw.suffix.lower() not in (".h5", ".hdf5"):
        raise ValueError("The original HDF5 must be beside this review.")
    review = scan(raw, Rules(**state["rules"]), Trigger(**state["trigger"]))
    if (review.fingerprint != state["sha256"] or
            [s.event.sample for s in review.strikes] != [h["sample"] for h in state["hits"]]):
        raise ValueError("Original recording or triggers have changed. Open the HDF5 for a fresh review.")
    review.strikes = [s.decide(h["override"]) for s, h in zip(review.strikes, state["hits"])]
    return review

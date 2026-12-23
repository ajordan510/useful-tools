"""Impact testing in engineering units. No hardware or GUI dependencies."""

from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

# The virtual article is a simply supported beam with three retained modes.
# These coordinates and pulse lengths are illustrative, not transducer specs.
RATE = 12_800
SAMPLES = 2 * RATE
PRE = RATE // 20
TIPS = {"Soft": 36, "Medium": 14, "Hard": 6}  # samples per half-sine
BAND_DB = -20.0
MAX_HITS = 40
MODES = (72, 288, 648)
POINTS = (("AI0", 101, "+Z", 0.23), ("AI1", 102, "+Z", 0.41),
          ("AI2", 103, "+Z", 0.78))


@dataclass
class Hit:
    data: np.ndarray  # [force N, response 1 g, response 2 g] x samples
    included: bool = True
    issue: str = field(init=False)

    def __post_init__(self):
        if self.data.shape != (len(POINTS), SAMPLES) or not np.isfinite(self.data).all():
            raise ValueError("Expected three finite, synchronous demo traces.")
        self.issue = check_pulse(self.data[0])
        if self.issue:
            self.included = False


def check_pulse(force):
    """Demo QC only. Count distinct excursions above 15% of absolute peak."""
    magnitude = np.abs(force - np.mean(force[:PRE // 2]))
    if magnitude.max() < 1.0:
        return "Weak hit"
    high = magnitude >= magnitude.max() * 0.15
    if high[0] or high[-1]:
        return "Truncated"
    if np.count_nonzero(np.diff(high.astype(int)) == 1) > 1:
        return "Double hit"
    return ""


@dataclass
class Run:
    tip: str = "Medium"
    hits: list[Hit] = field(default_factory=list)
    created: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self):
        if self.tip not in TIPS or len(self.hits) > MAX_HITS:
            raise ValueError("Invalid demo run.")

    def add(self, double=False):
        if len(self.hits) >= MAX_HITS:
            raise ValueError("Save this run and start a new one.")
        self.hits.append(simulate(self.tip, len(self.hits), double))

    def estimate(self):
        keep = [hit.data for hit in self.hits if hit.included and not hit.issue]
        return estimate(np.stack(keep), RATE) if keep else None


def simulate(tip, index, double=False):
    """Reproducible taps with independent response noise and force variation."""
    rng = np.random.default_rng(1017 + index)
    width = TIPS[tip]
    pulse = rng.uniform(45, 70) * np.sin(np.pi * np.arange(width) / width)
    force = np.zeros(SAMPLES)
    force[PRE:PRE + width] = pulse
    if double:
        j = PRE + round(0.011 * RATE)
        force[j:j + width] = 0.42 * pulse

    # Pad to keep the periodic image of the decay out of the pretrigger.
    nfft = 2 * SAMPLES
    freq = np.fft.rfftfreq(nfft, 1 / RATE)
    w = 2 * np.pi * freq
    positions = np.array([p[3] for p in POINTS])
    response = np.zeros((2, len(w)), complex)
    for n, (fn, zeta) in enumerate(zip(MODES, (0.012, 0.007, 0.005)), 1):
        phi = np.sin(n * np.pi * positions)
        wn = 2 * np.pi * fn
        # Unit modal masses in kg, scaled to g/N.
        accel = -w**2 / (wn**2 - w**2 + 2j * zeta * wn * w) / 9.80665
        response += phi[0] * phi[1:, None] * accel
    g = np.fft.irfft(response * np.fft.rfft(force, nfft), nfft, axis=-1)[:, :SAMPLES]
    g += rng.normal(0, 0.0015, g.shape)
    return Hit(np.vstack((force, g)))


@dataclass(frozen=True)
class Estimate:
    frequency: np.ndarray
    h1: np.ndarray  # response x bin, complex, g/N
    coherence: np.ndarray
    force_db: np.ndarray  # relative to strongest non-DC bin
    count: int


def estimate(records, rate):
    """SIMO H1 and ordinary magnitude-squared coherence from an ensemble.

    Axis order is hit, channel (force first), time. Rectangular window.
    Constant FFT scaling cancels in the ratios. Unusable bins are NaN.
    """
    if (records.ndim != 3 or records.shape[0] < 1 or records.shape[1] < 2
            or records.shape[2] < 4 or not np.isfinite(records).all()
            or not np.isfinite(rate) or rate <= 0):
        raise ValueError("Expected finite impact records and a positive sample rate.")
    freq = np.fft.rfftfreq(records.shape[-1], 1 / rate)
    fft = np.fft.rfft(records, axis=-1)
    x, y = fft[:, :1], fft[:, 1:]
    xx = np.sum(np.abs(x)**2, axis=0)[0]
    yy = np.sum(np.abs(y)**2, axis=0)
    yx = np.sum(y * x.conj(), axis=0)
    reference = xx[1:].max()
    with np.errstate(divide="ignore"):
        db = 10 * np.log10(xx / reference) if reference else np.full_like(xx, -np.inf)
    valid = (freq > 0) & (db >= BAND_DB)
    h1 = np.full_like(yx, np.nan + 1j * np.nan)
    np.divide(yx, xx, out=h1, where=valid)
    coh = np.full_like(yy, np.nan)
    if len(records) > 1:
        np.divide(abs(yx)**2, xx * yy, out=coh, where=valid & (yy > 0))
        np.clip(coh, 0, 1, out=coh)
    return Estimate(freq, h1, coh, db, len(records))

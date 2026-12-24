"""Append-only raw voltage recording. All HDF5 calls live on the stream worker."""

from dataclasses import asdict
from datetime import datetime, timezone
import json
import math

import h5py
import numpy as np

from . import __version__
from .capture import load_snapshot, RATE
from .live import BLOCK, Channel, decode, encode

SCHEMA = "spectral-lab/continuous/1"
BARE = "spectral-lab/voltage-check/1"


class Recorder:
    def __init__(self, path, channels, rate, source, device, trigger, first, started,
                 *, tip="", serial="", wait=0, rules=None):
        profile = encode(channels)
        self.file = h5py.File(path, "x")
        self.first, self.count, self.rate = first, 0, rate
        self.path = path
        try:
            f = self.file
            f.attrs.update(schema=SCHEMA, version=__version__, source=source, device=device,
                           complete=False, profile=profile, sample_rate=rate, first_sample=first,
                           stream_started=started, requested_rate=RATE, range_volts=10.,
                           trigger=json.dumps(asdict(trigger) if trigger else None),
                           saved_samples=0, simulated_tip=tip, device_serial=serial,
                           post_commit_wait_s=wait)
            if rules is not None and trigger is not None:
                f.attrs["impact_rules"] = json.dumps(asdict(rules), allow_nan=False)
            group = f.create_group("flight_001")
            self.meta = group.create_group("metadata")
            self.meta.attrs.update(flight_id=source, vehicle="Bench", test_type="Time history",
                                   date=datetime.now(timezone.utc).isoformat(), duration=0.,
                                   description=f"{source} / raw inputs in volts")
            self.events = group.create_dataset("impacts", (0, 2), maxshape=(None, 2), dtype="i8")
            self.events.attrs["columns"] = "sample from file start,possible double hit"
            inputs = group.create_group("channels")
            self.time = None
            self.traces = {}
            for c in channels:
                if not c.enabled:
                    continue
                node = inputs.create_group(c.key)
                node.attrs.update(sample_rate=rate, units="V", start_time=0., description=c.label,
                                  sensor_id=c.serial, location=c.grid + c.axis, factor=c.factor,
                                  display_units=c.units, model=c.model, axis=c.axis, grid=c.grid,
                                  coupling=c.coupling, iepe_mA=2.1 if c.powered and source == "USB-4431" else 0.)
                if self.time is None:
                    self.time = self.vector(node, "time")
                else:
                    node["time"] = self.time
                self.traces[c.index] = self.vector(node, "data")
            f.flush()
        except BaseException:
            self.file.close()
            raise

    @staticmethod
    def vector(node, name):
        return node.create_dataset(name, (0,), maxshape=(None,), chunks=(BLOCK * 10,), dtype="f8")

    def append(self, start, raw, events):
        if start != self.first + self.count:
            raise ValueError("Recording discontinuity. File left incomplete.")
        end = self.count + raw.shape[1]
        self.time.resize((end,))
        self.time[self.count:end] = np.arange(self.count, end) / self.rate
        for i, vector in self.traces.items():
            vector.resize((end,))
            vector[self.count:end] = raw[i]
        for event in events:
            if event.sample - event.pre >= self.first:
                j = len(self.events)
                self.events.resize((j + 1, 2))
                self.events[j] = (event.sample - self.first, int(event.double))
        if end // RATE != self.count // RATE:
            self.file.attrs.modify("saved_samples", end)
            self.file.flush()
        self.count = end

    def close(self, complete):
        try:
            self.file.attrs.modify("saved_samples", self.count)
            self.meta.attrs.modify("duration", self.count / self.rate)
            self.file.flush()
            self.file.attrs.modify("complete", bool(complete and self.count))
        finally:
            self.file.close()


class Replay:
    """Validate the layout before playback and read long files a block at a time."""

    def __init__(self, path):
        self.file = h5py.File(path, "r")
        try:
            attrs = self.file.attrs
            self.bare = attrs.get("schema") == BARE
            if self.bare:
                _, _, self.rate, self.samples, _ = load_snapshot(path)
                self.channels = tuple(Channel(i, "Open input") for i in range(4))
                self.size = self.samples.shape[1]
                self.source = "Open inputs"
                return
            if attrs.get("schema") != SCHEMA or not attrs.get("complete"):
                raise ValueError("Choose a completed Spectral Lab time history or voltage check.")
            self.channels = decode(attrs["profile"], disarm=False)
            self.rate = float(attrs["sample_rate"])
            self.size = int(attrs["saved_samples"])
            self.source = attrs["source"]
            if self.source not in ("Simulation", "USB-4431") or not math.isclose(
                    self.rate, RATE, rel_tol=1e-6) or self.size <= 0:
                raise ValueError("Invalid source, sample rate or length.")
            self.inputs = self.file["flight_001/channels"]
            for c in self.channels:
                if c.enabled:
                    node = self.inputs[c.key]
                    if (node.attrs["units"] != "V" or node.attrs["sample_rate"] != self.rate
                            or any(node[key].shape != (self.size,) for key in ("data", "time"))):
                        raise ValueError(f"Invalid {c.key} record.")
        except BaseException:
            self.file.close()
            raise

    def blocks(self):
        for i in range(0, self.size, BLOCK):
            end = min(i + BLOCK, self.size)
            if self.bare:
                yield i, self.samples[:, i:end]
                continue
            data = np.zeros((4, end - i))
            for c in self.channels:
                if c.enabled:
                    node = self.inputs[c.key]
                    if not np.array_equal(node["time"][i:end], np.arange(i, end) / self.rate):
                        raise ValueError(f"Time discontinuity in {c.key}.")
                    data[c.index] = node["data"][i:end]
            yield i, data

    def close(self):
        self.file.close()

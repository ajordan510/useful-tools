"""One Spectral Lab run per file, one SpectralEdge flight per impact."""

import csv
from pathlib import Path
from tempfile import NamedTemporaryFile

import h5py
import numpy as np

from . import __version__
from .impact import BAND_DB, MAX_HITS, POINTS, PRE, RATE, SAMPLES, Hit, Run

SCHEMA = "spectral-lab/simulated-beam/1"


def save_run(path, run):
    if not run.hits:
        raise ValueError("Add an impact before saving.")
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        with h5py.File(tmp, "w") as out:
            out.attrs.update(schema=SCHEMA, version=__version__, source="simulation",
                             created=run.created, tip=run.tip, pretrigger_samples=PRE,
                             estimator="H1", window="rectangular", force_floor_db=BAND_DB)
            time = (np.arange(SAMPLES) - PRE) / RATE
            for i, hit in enumerate(run.hits, 1):
                group = out.create_group(f"flight_{i:03d}")
                status = hit.issue or ("Included" if hit.included else "Excluded")
                group.create_group("metadata").attrs.update(
                    flight_id=f"SIM · Hit {i:02d} · {status}", date=run.created,
                    description=f"Simulated beam / {run.tip} tip / {status}",
                    vehicle="Virtual beam", test_type="Simulated impact",
                    duration=SAMPLES / RATE, included=hit.included, issue=hit.issue)
                channels = group.create_group("channels")
                for j, (name, grid, axis, _) in enumerate(POINTS):
                    channel = channels.create_group(name)
                    channel.attrs.update(sample_rate=RATE, units="g" if j else "N",
                                         start_time=time[0], grid=grid, axis=axis,
                                         location=f"GRID {grid} {axis}", sensor_id=f"SIM-{name}",
                                         description="Acceleration" if j else "Force")
                    channel.create_dataset("time", data=time)
                    channel.create_dataset("data", data=hit.data[j])
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load_run(path):
    """Only replay this version's fixed demo format, never relabel measured data."""
    with h5py.File(path, "r") as src:
        if (src.attrs.get("schema") != SCHEMA or src.attrs.get("source") != "simulation"
                or src.attrs.get("pretrigger_samples") != PRE or not 1 <= len(src) <= MAX_HITS):
            raise ValueError("Choose a Spectral Lab v1 simulated beam HDF5 run.")
        run = Run(tip=src.attrs["tip"], created=src.attrs["created"])
        for i in range(1, len(src) + 1):
            group = src[f"flight_{i:03d}"]
            traces = []
            for j, (name, grid, axis, _) in enumerate(POINTS):
                channel = group["channels"][name]
                attr = channel.attrs
                if (attr["sample_rate"] != RATE or attr["grid"] != grid or attr["axis"] != axis
                        or attr["units"] != ("g" if j else "N")
                        or channel["data"].shape != (SAMPLES,)
                        or channel["data"].dtype.kind != "f"
                        or channel["time"].shape != (SAMPLES,)
                        or not np.array_equal(channel["time"][:], (np.arange(SAMPLES) - PRE) / RATE)):
                    raise ValueError("Inconsistent channel mapping or time base.")
                traces.append(channel["data"][:])
            run.hits.append(Hit(np.stack(traces), bool(group["metadata"].attrs["included"])))
        return run


def export_csv(path, run):
    result = run.estimate()
    if result is None:
        raise ValueError("No included hits.")
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "tip", "averages", "input_dof", "response_dof",
                         "Hz", "H1_real_g_per_N", "H1_imag_g_per_N", "coherence", "force_dB_rel"])
        for j, (_, grid, axis, _) in enumerate(POINTS[1:]):
            for k in np.flatnonzero(np.isfinite(result.h1[j])):
                z, coh = result.h1[j, k], result.coherence[j, k]
                writer.writerow(["simulation", run.tip, result.count, f"{POINTS[0][1]}{POINTS[0][2]}",
                                 f"{grid}{axis}", result.frequency[k], z.real, z.imag,
                                 coh if np.isfinite(coh) else "", result.force_db[k]])

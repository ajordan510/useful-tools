"""Explicit, input-only USB-4431 commissioning snapshot with all BNCs empty."""

import argparse
from datetime import datetime, timezone
from pathlib import Path

RATE = 12_800
COUNT = RATE * 2


def acquire(device, driver):
    """Read four voltage channels together. Do not fall back on driver errors."""
    import numpy as np

    product = device.product_type.upper().replace(" ", "").replace("-", "")
    if product not in ("USB4431", "NIUSB4431") or device.dev_is_simulated:
        raise ValueError("Select a physical NI USB-4431 by its exact NI MAX name.")
    constants = driver.constants
    with driver.Task() as task:
        for i in range(4):
            ch = task.ai_channels.add_ai_voltage_chan(f"{device.name}/ai{i}",
                                                      min_val=-10.0, max_val=10.0)
            ch.ai_excit_src = constants.ExcitationSource.NONE
            ch.ai_coupling = constants.Coupling.AC
        task.timing.cfg_samp_clk_timing(RATE, sample_mode=constants.AcquisitionType.FINITE,
                                        samps_per_chan=COUNT)
        task.control(constants.TaskMode.TASK_COMMIT)
        rate = float(task.timing.samp_clk_rate)
        if not np.isfinite(rate) or rate <= 0:
            raise ValueError("Invalid sample rate reported by NI-DAQmx.")
        samples = np.asarray(task.read(number_of_samples_per_channel=COUNT, timeout=8.0))
    if samples.shape != (4, COUNT) or not np.isfinite(samples).all():
        raise ValueError("Incomplete or non-finite data. Snapshot rejected.")
    return rate, samples


def save_snapshot(path, device_name, rate, samples, *, started=None):
    import h5py
    import numpy as np

    # Exclusive creation protects earlier measurements. Separate schema from simulation.
    with h5py.File(path, "x") as out:
        out.attrs.update(schema="spectral-lab/voltage-check/1", source="NI USB-4431",
                         device=device_name, requested_rate=RATE, coupling="AC", iepe=False)
        group = out.create_group("flight_001")
        group.create_group("metadata").attrs.update(
            flight_id="DAQ check", date=started or datetime.now(timezone.utc).isoformat(),
            duration=COUNT/rate, description="Open inputs, uncalibrated voltage check",
            vehicle="Bench", test_type="Commissioning")
        channels = group.create_group("channels")
        for i, trace in enumerate(samples):
            channel = channels.create_group(f"AI{i}")
            channel.attrs.update(sample_rate=rate, units="V", start_time=0.0,
                                 description="AC voltage / IEPE off")
            channel.create_dataset("time", data=np.arange(COUNT) / rate)
            channel.create_dataset("data", data=trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device", help="Exact NI MAX name, e.g. Dev1")
    parser.add_argument("output", type=Path, help="New .h5 file")
    args = parser.parse_args()
    if args.output.exists() or args.output.suffix.lower() not in (".h5", ".hdf5"):
        parser.error("Select a new .h5 or .hdf5 file.")
    try:
        import nidaqmx
        import nidaqmx.constants
        from nidaqmx.system import System
        devices = {d.name: d for d in System.local().devices}
        if args.device not in devices:
            raise ValueError("Device missing. Check NI MAX and the exact device name.")
        rate, data = acquire(devices[args.device], nidaqmx)
        save_snapshot(args.output, args.device, rate, data)
    except Exception as exc:
        parser.error(f"Voltage check failed. Check NI MAX, setup and connection. {exc}")
    print(f"Saved {data.shape} samples at {rate:g} Hz to {args.output}.")
    print("Open inputs verify data transfer only. Ignore voltage levels.")


if __name__ == "__main__":
    main()

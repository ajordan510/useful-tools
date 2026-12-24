"""Read-only installation check. No DAQmx tasks, resets, excitation or output."""

from importlib.metadata import PackageNotFoundError, version
import platform
import sys

# Planning inventory only. Deliberately separate from the simulation.
CHANNEL_PLAN = (
    ("AI0", "PCB 086B02", "Identify head and tip, verify mV/N or mV/lbf"),
    ("AI1", "PCB 303A03", "10-32 plug to 070A02 adapter. Verify polarity and mV/g"),
    ("AI2", "PCB 302A07", "Check cable, excitation and serial-specific mV/g"),
    ("AI3", "Spare", "Leave disconnected"),
)


def environment():
    lines = [f"Python {platform.python_version()}  /  {platform.system()} {platform.version()}",
             sys.executable, ""]
    for name in ("numpy", "h5py", "PyQt6", "pyqtgraph", "pyNastran", "nidaqmx"):
        try:
            lines.append(f"{name:14}  {version(name)}")
        except PackageNotFoundError:
            lines.append(f"{name:14}  missing")
    return "\n".join(lines)


def inventory():
    from .ni_windows import Driver
    driver = Driver()
    return driver.version(), driver.devices()


def report():
    lines = [environment(), ""]
    try:
        runtime, devices = inventory()
        lines.append("NI-DAQmx " + runtime)
        for device in devices:
            kind = "SIMULATED" if device.simulated else "configured"
            lines.append(f"{device.name}   {device.product}   [{kind}]")
        if any(device.eligible for device in devices):
            lines.append("USB-4431 listed. Confirm connection with Self-Test in NI MAX.")
        else:
            lines.append("No physical USB-4431 listed. Check USB and NI MAX.")
    except Exception as exc:  # Missing DLLs and driver errors vary by DAQmx version.
        lines.extend([f"NI query failed: {exc}", "Check the driver installation and NI MAX."])
    lines.extend(["", "The Windows hardware check uses NI-DAQmx directly.",
                  "The Python nidaqmx and pyNastran packages are optional here.",
                  "Inventory only. No input or output task started."])
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())

"""Read-only installation check. No DAQmx tasks, resets, excitation or output."""

from importlib.metadata import PackageNotFoundError, version
import platform
import sys

# Planning inventory only. Deliberately separate from the simulation.
CHANNEL_PLAN = (
    ("AI0", "PCB 086B02", "Identify head and tip, verify mV/N or mV/lbf"),
    ("AI1", "PCB 303A03", "Verify serial, lead polarity and mV/g"),
    ("AI2", "PCB 301A07 ?", "Confirm model, excitation and mV/g"),
    ("AI3", "Spare", "Leave disconnected"),
)


def report():
    lines = [f"Python {platform.python_version()}  /  {platform.system()} {platform.version()}",
             sys.executable, ""]
    for name in ("numpy", "h5py", "PyQt6", "pyqtgraph", "pyNastran", "nidaqmx"):
        try:
            lines.append(f"{name:14}  {version(name)}")
        except PackageNotFoundError:
            lines.append(f"{name:14}  missing")
    lines.append("")
    try:
        from nidaqmx.system import System
        system = System.local()
        lines.append("NI-DAQmx " + ".".join(map(str, system.driver_version)))
        found = False
        for device in system.devices:
            kind = "SIMULATED" if device.dev_is_simulated else "configured"
            lines.append(f"{device.name}   {device.product_type}   [{kind}]")
            if "USB4431" in device.product_type.replace("-", "").replace(" ", "").upper():
                lines.append("Inputs   " + ", ".join(c.name for c in device.ai_physical_chans))
                found |= not device.dev_is_simulated
        if found:
            lines.append("USB-4431 listed. Confirm connection with Self-Test in NI MAX.")
        else:
            lines.append("No physical USB-4431 listed. Check USB and NI MAX.")
    except ModuleNotFoundError as exc:
        lines.extend([str(exc), "Run setup.bat for Python dependencies. Install NI-DAQmx separately."])
    except Exception as exc:  # Missing DLLs and driver errors vary by DAQmx version.
        lines.extend([f"NI query failed: {exc}", "Check the driver installation and NI MAX."])
    lines.extend(["", "Inventory only. No input or output task started."])
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())

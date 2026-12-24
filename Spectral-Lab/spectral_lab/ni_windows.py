"""Small Windows NI-DAQmx C interface for the bare USB-4431 check only.

Signatures and constants follow NI's installed NIDAQmx.h. No reset, analog
output, or excitation enable entry points. Nothing loads the DLL on import.
"""

from array import array
import ctypes as ct
from dataclasses import dataclass
from datetime import datetime, timezone
import math
import multiprocessing
import os
from pathlib import Path
import time

from .capture import COUNT, RATE, SETTLE_SECONDS

I, U, D = ct.c_int32, ct.c_uint32, ct.c_double
HANDLE, STR = ct.c_void_p, ct.c_char_p
P = ct.POINTER
CFG_DEFAULT, VOLTS, AC, NONE = -1, 10348, 10045, 10230
RISING, FINITE, COMMIT, BY_CHANNEL = 10280, 10178, 3, 0

SIGNATURES = {
    "GetExtendedErrorInfo": (STR, U),
    "GetErrorString": (I, STR, U),
    "GetSysNIDAQMajorVersion": (P(U),),
    "GetSysNIDAQMinorVersion": (P(U),),
    "GetSysNIDAQUpdateVersion": (P(U),),
    "GetSysDevNames": (STR, U),
    "GetDevProductType": (STR, STR, U),
    "GetDevIsSimulated": (STR, P(U)),
    "GetDevSerialNum": (STR, P(U)),
    "GetDevAIPhysicalChans": (STR, STR, U),
    "SelfTestDevice": (STR,),
    "CreateTask": (STR, P(HANDLE)),
    "CreateAIVoltageChan": (HANDLE, STR, STR, I, D, D, I, STR),
    "SetAIExcitSrc": (HANDLE, STR, I),
    "SetAICoupling": (HANDLE, STR, I),
    "CfgSampClkTiming": (HANDLE, STR, D, I, I, ct.c_uint64),
    "TaskControl": (HANDLE, I),
    "GetAIExcitSrc": (HANDLE, STR, P(I)),
    "GetAICoupling": (HANDLE, STR, P(I)),
    "GetSampClkRate": (HANDLE, P(D)),
    "StartTask": (HANDLE,),
    "ReadAnalogF64": (HANDLE, I, D, U, P(D), U, P(I), P(U)),
    "ClearTask": (HANDLE,),
}


@dataclass(frozen=True)
class Device:
    name: str
    product: str
    simulated: bool
    serial: int

    @property
    def eligible(self):
        model = self.product.upper().replace("-", "").replace(" ", "")
        return not self.simulated and model in {"USB4431", "NIUSB4431"}


class Driver:
    def __init__(self, library=None, *, progress=None):
        self.progress = progress
        if library is None:
            if os.name != "nt":
                raise OSError("The native hardware check requires Windows and NI-DAQmx.")
            path = Path(os.environ["SystemRoot"]) / "System32" / "nicaiu.dll"
            if not path.is_file():
                raise OSError("NI-DAQmx library missing. Install NI-DAQmx and restart Windows.")
            library = ct.WinDLL(str(path))
        self.dll = library
        for key, args in SIGNATURES.items():
            function = getattr(library, "DAQmx" + key)
            function.restype = I
            function.argtypes = args

    def call(self, key, *args):
        operation = "DAQmx" + key
        if len(args) > 1 and isinstance(args[1], bytes) and args[1]:
            operation += f" [{args[1].decode('ascii')}]"
        if self.progress:
            self.progress(operation)
        try:
            status = getattr(self.dll, "DAQmx" + key)(*args)
        except (OSError, ct.ArgumentError) as exc:
            raise RuntimeError(f"{operation} failed. {exc}") from exc
        if not status:
            return
        # Stop on warnings as well. Do not silently accept a coerced configuration.
        buf = ct.create_string_buffer(4096)
        try:
            if status < 0:
                self.dll.DAQmxGetExtendedErrorInfo(buf, len(buf))
            if not buf.value:
                self.dll.DAQmxGetErrorString(status, buf, len(buf))
        except (OSError, ct.ArgumentError) as exc:
            raise RuntimeError(f"{operation} ({status}). Error lookup failed. {exc}") from exc
        detail = buf.value.decode(errors="replace").strip()
        if status == -200090:
            detail = ("A DAQmx component could not load in this process. "
                      "Check Self-Test in NI MAX, then relaunch Spectral Lab from Windows. "
                      "If both fail, check the NI installation.")
        raise RuntimeError(f"{operation} ({status}). {detail}")

    def number(self, key, *args, kind=U):
        value = kind()
        self.call(key, *args, ct.byref(value))
        return value.value

    def string(self, key, *args):
        buf = ct.create_string_buffer(8192)
        self.call(key, *args, buf, len(buf))
        return buf.value.decode("ascii")

    def version(self):
        return ".".join(str(self.number(f"GetSysNIDAQ{part}Version"))
                        for part in ("Major", "Minor", "Update"))

    def devices(self):
        devices = []
        for value in self.string("GetSysDevNames").split(","):
            name = value.strip()
            if not name:
                continue
            key = name.encode("ascii")
            model = self.string("GetDevProductType", key)
            simulated = bool(self.number("GetDevIsSimulated", key))
            device = Device(name, model, simulated, 0)
            if device.eligible:
                device = Device(name, model, False, self.number("GetDevSerialNum", key))
            devices.append(device)
        return devices

    def validate(self, device):
        if not device.eligible or device not in self.devices():
            raise ValueError("Device missing, changed or simulated. Rescan the USB-4431.")
        name = device.name.encode("ascii")
        physical = self.string("GetDevAIPhysicalChans", name)
        available = {ch.strip().lstrip("/").lower() for ch in physical.split(",")}
        expected = {f"{device.name.lower()}/ai{i}" for i in range(4)}
        if available != expected and available != {f"{device.name.lower()}/ai0:3"}:
            raise ValueError("Expected AI0 through AI3. Check the input list in NI MAX.")

    def self_test(self, device):
        self.validate(device)
        self.call("SelfTestDevice", device.name.encode("ascii"))

    def snapshot(self, device, *, settle=False, countdown=None):
        """Two seconds of AC voltage, no sensor power. Always release the task."""
        self.validate(device)
        names = [f"{device.name}/ai{i}".encode("ascii") for i in range(4)]
        handle = HANDLE()
        failure = None
        try:
            self.call("CreateTask", b"", ct.byref(handle))
            if not handle.value:
                raise RuntimeError("DAQmxCreateTask returned an empty task handle.")
            for ch in names:
                # Match NI's Python binding for an unused custom scale.
                self.call("CreateAIVoltageChan", handle, ch, b"", CFG_DEFAULT,
                          -10.0, 10.0, VOLTS, b"")
                self.call("SetAIExcitSrc", handle, ch, NONE)
                self.call("SetAICoupling", handle, ch, AC)
            self.call("CfgSampClkTiming", handle, b"", RATE, RISING, FINITE, COUNT)
            self.call("TaskControl", handle, COMMIT)
            for ch in names:
                if (self.number("GetAIExcitSrc", handle, ch, kind=I) != NONE
                        or self.number("GetAICoupling", handle, ch, kind=I) != AC):
                    raise RuntimeError(f"{ch.decode()}. Cannot verify AC coupling and excitation off.")
            rate = self.number("GetSampClkRate", handle, kind=D)
            if not math.isclose(rate, RATE, rel_tol=1e-6):
                raise ValueError(f"DAQmxGetSampClkRate returned {rate:g} Hz. Expected {RATE} Hz.")
            # NI USB-443x Calibration Procedure, p. 5. Wait with the same task
            # committed, after AC coupling has actually been applied to the inputs.
            if settle:
                for remaining in range(SETTLE_SECONDS, 0, -1):
                    if countdown:
                        countdown(remaining)
                    time.sleep(1)
                if countdown:
                    countdown(0)
            # Keep Qt, NumPy and HDF5 out of the acquisition process during NI calls.
            data = array("d", [math.nan]) * (4 * COUNT)
            buffer = (D * len(data)).from_buffer(data)
            count = I()
            started = datetime.now(timezone.utc).isoformat()
            self.call("StartTask", handle)
            # The last parameter is reserved and must remain NULL.
            self.call("ReadAnalogF64", handle, COUNT, 8.0, BY_CHANNEL,
                      buffer, len(data), ct.byref(count), None)
            if count.value != COUNT or not all(map(math.isfinite, data)):
                raise RuntimeError("Incomplete voltage record. Check USB and run Self-Test again.")
        except Exception as exc:
            failure = exc
            raise
        finally:
            if handle.value:
                try:
                    self.call("ClearTask", handle)
                except RuntimeError as cleanup:
                    if failure is None:
                        raise
                    raise RuntimeError(f"{failure}\nCleanup also failed. {cleanup}") from failure
        return rate, data, started


def _capture_worker(device, pipe, settle):
    """One finite capture on a fresh process's main thread, without desktop libraries."""
    with pipe:
        try:
            def progress(name):
                pipe.send(("step", name))

            def countdown(seconds):
                pipe.send(("settling", seconds))

            driver = Driver(progress=progress)
            result = driver.snapshot(device, settle=settle, countdown=countdown)
        except Exception as exc:
            pipe.send(("error", str(exc)))
        else:
            pipe.send(("record", result))


def isolated_snapshot(device, *, settle=False, countdown=None):
    """Keep a native fault out of the GUI and report the last NI call on abnormal exit."""
    import numpy as np

    ctx = multiprocessing.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_capture_worker, args=(device, writer, settle))
    step = "loading NI-DAQmx"
    with reader, writer:
        process.start()
        writer.close()
        try:
            while True:
                try:
                    if not reader.poll(45):
                        raise RuntimeError(f"Capture timed out during {step}.")
                    tag, value = reader.recv()
                except (EOFError, OSError) as exc:
                    raise RuntimeError(f"Capture process stopped during {step}.") from exc
                if tag == "settling":
                    step = "AC settling"
                    if countdown:
                        countdown(value)
                elif tag == "step":
                    step = value
                else:
                    break
        finally:
            process.join(2)
            if process.is_alive():
                process.terminate()
                process.join()
            code = process.exitcode
            process.close()
    if tag == "error":
        raise RuntimeError(value)
    if code or tag != "record":
        raise RuntimeError(f"Capture process failed after {step} (exit {code}).")
    rate, samples, started = value
    return rate, np.frombuffer(samples, dtype=np.float64).reshape(4, COUNT), started

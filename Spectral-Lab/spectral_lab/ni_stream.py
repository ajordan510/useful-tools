"""Input-only USB-4431 streaming in an isolated process. No GUI or NumPy imports."""

from array import array
from contextlib import contextmanager
import ctypes as ct
from datetime import datetime, timezone
import math
import multiprocessing

from .capture import RATE, SETTLE_SECONDS
from .ni_windows import (AC, CFG_DEFAULT, COMMIT, D, Driver, HANDLE, I, NONE, P,
                         RISING, STR, U, VOLTS, BY_CHANNEL)

CONTINUOUS, DC, CURRENT, INTERNAL = 10123, 10050, 10134, 10200
IEPE = 0.0021  # amperes, USB-4431
FAULTS = {"Overloaded": "overload", "OpenCurrentLoop": "open circuit", "Overcurrent": "short circuit"}
UNCERTAIN = ("IEPE shutdown unconfirmed. Leave signal cables connected. "
             "Unplug USB and turn off any external sensor power before changing wiring.")


class StreamDriver(Driver):
    def __init__(self, library=None):
        super().__init__(library)
        signatures = {"SetAIExcitVal": (HANDLE, STR, D), "GetAIExcitVal": (HANDLE, STR, P(D)),
                      "SetAIExcitVoltageOrCurrent": (HANDLE, STR, I),
                      "GetAIExcitVoltageOrCurrent": (HANDLE, STR, P(I))}
        for prop in FAULTS:
            signatures[f"GetRead{prop}ChansExist"] = (HANDLE, P(U))
            signatures[f"GetRead{prop}Chans"] = (HANDLE, STR, U)
        for name, args in signatures.items():
            fn = getattr(self.dll, "DAQmx" + name)
            fn.argtypes, fn.restype = args, I

    @contextmanager
    def task(self):
        handle = HANDLE()
        try:
            self.call("CreateTask", b"", ct.byref(handle))
            if not handle.value:
                raise RuntimeError("DAQmxCreateTask returned an empty handle.")
            yield handle
        finally:
            if handle.value:
                self.call("ClearTask", handle)

    def configure(self, handle, device, modes, *, disarm=()):
        channels = [f"{device.name}/ai{i}".encode("ascii") for i in range(4)]
        for i, (name, mode) in enumerate(zip(channels, modes)):
            self.call("CreateAIVoltageChan", handle, name, b"", CFG_DEFAULT, -10., 10., VOLTS, b"")
            self.call("SetAICoupling", handle, name, DC if mode == "DC" else AC)
            if mode == "AC + IEPE":
                self.call("SetAIExcitVoltageOrCurrent", handle, name, CURRENT)
                self.call("SetAIExcitSrc", handle, name, INTERNAL)
                self.call("SetAIExcitVal", handle, name, IEPE)
            else:
                if i in disarm:
                    self.call("SetAIExcitVal", handle, name, 0.)
                self.call("SetAIExcitSrc", handle, name, NONE)
        self.call("CfgSampClkTiming", handle, b"", RATE, RISING, CONTINUOUS, RATE * 5)
        self.call("TaskControl", handle, COMMIT)
        for i, (name, mode) in enumerate(zip(channels, modes)):
            power = mode == "AC + IEPE"
            if self.number("GetAIExcitSrc", handle, name, kind=I) != (INTERNAL if power else NONE):
                raise RuntimeError(f"AI{i} excitation source mismatch.")
            if power and (self.number("GetAIExcitVoltageOrCurrent", handle, name, kind=I) != CURRENT
                          or not math.isclose(self.number("GetAIExcitVal", handle, name, kind=D),
                                              IEPE, rel_tol=1e-6)):
                raise RuntimeError(f"AI{i} could not verify 2.1 mA current.")
            if i in disarm and self.number("GetAIExcitVal", handle, name, kind=D) != 0:
                raise RuntimeError(f"AI{i} did not report zero excitation.")
            if self.number("GetAICoupling", handle, name, kind=I) != (DC if mode == "DC" else AC):
                raise RuntimeError(f"AI{i} coupling mismatch.")
        rate = self.number("GetSampClkRate", handle, kind=D)
        if not math.isclose(rate, RATE, rel_tol=1e-6):
            raise RuntimeError(f"Unexpected DAQ rate {rate:g} Hz.")
        return rate

    def disarm(self, device, powered):
        # Clearing a task alone can leave current enabled. Commit a passive task.
        with self.task() as handle:
            self.configure(handle, device, ("AC",) * 4, disarm=powered)

    def stream(self, device, modes, confirmed, stop, send):
        if len(modes) != 4 or any(m not in ("AC", "DC", "AC + IEPE") for m in modes):
            raise ValueError("Invalid input modes.")
        powered = tuple(i for i, m in enumerate(modes) if m == "AC + IEPE")
        if powered != confirmed:
            raise ValueError("IEPE confirmation does not match the active inputs.")
        self.validate(device)
        if stop.is_set():
            return
        if powered:
            self.disarm(device, powered)  # Prove that the off configuration works first.
        checks = list(FAULTS) if powered else ["Overloaded"]
        failure = None
        try:
            with self.task() as handle:
                if stop.is_set():
                    return
                rate = self.configure(handle, device, modes)
                if any(m != "DC" for m in modes):
                    for left in range(SETTLE_SECONDS, 0, -1):
                        send(("status", f"AC settling  /  {left} s until monitoring"))
                        if stop.wait(1):
                            return
                if stop.is_set():
                    return
                started = datetime.now(timezone.utc).isoformat()
                self.call("StartTask", handle)
                send(("ready", (rate, started)))
                size, start = RATE // 10, 0
                while not stop.is_set():
                    raw = array("d", [math.nan]) * (4 * size)
                    count = I()
                    self.call("ReadAnalogF64", handle, size, 2., BY_CHANNEL,
                              (D * len(raw)).from_buffer(raw), len(raw), ct.byref(count), None)
                    if count.value != size or not all(map(math.isfinite, raw)):
                        raise RuntimeError("Incomplete NI read. Check the USB connection.")
                    for prop in checks.copy():
                        try:
                            fault = self.number(f"GetRead{prop}ChansExist", handle)
                        except RuntimeError as exc:
                            if "(-200452)" not in str(exc) and "(-200077)" not in str(exc):
                                raise
                            checks.remove(prop)
                            send(("unavailable", FAULTS[prop]))
                            continue
                        if fault:
                            names = self.string(f"GetRead{prop}Chans", handle)
                            detail = f"NI {FAULTS[prop]} reported on {names}."
                            if prop == "OpenCurrentLoop":
                                detail += (" USB-4431 open threshold >19.5 V. "
                                           "Check both cable ends with power disconnected.")
                            raise RuntimeError(detail)
                    send(("block", (start, raw)))
                    start += size
        except Exception as exc:
            failure = exc
            raise
        finally:
            if powered:
                try:
                    self.disarm(device, powered)
                except Exception as exc:
                    prior = f"{failure} " if failure is not None else ""
                    raise RuntimeError(f"{prior}{UNCERTAIN} {exc}") from exc
                # Only the final committed task and readback can acknowledge shutdown.
                # Report it even when a sensor fault stopped the acquisition.
                send(("iepe_off", powered))


def _worker(device, modes, confirmed, stop, writer):
    with writer:
        try:
            StreamDriver().stream(device, modes, confirmed, stop, writer.send)
        except Exception as exc:
            writer.send(("error", str(exc)))
        else:
            writer.send(("done", None))


def messages(device, modes, confirmed, stop_requested):
    """Drain the pipe on stop so the child can finish its shutdown configuration."""
    ctx = multiprocessing.get_context("spawn")
    stop = ctx.Event()
    reader, writer = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker, args=(device, modes, confirmed, stop, writer))
    with reader, writer:
        proc.start()
        writer.close()
        try:
            while True:
                if stop_requested.is_set():
                    stop.set()
                try:
                    if not reader.poll(12):
                        raise RuntimeError("NI stream stalled.")
                    tag, value = reader.recv()
                except (OSError, EOFError) as exc:
                    raise RuntimeError("NI acquisition process disconnected.") from exc
                if tag == "error":
                    raise RuntimeError(value)
                if tag == "done":
                    break
                yield tag, value
        finally:
            stop.set()
            reader.close()
            proc.join(6)
            if proc.is_alive():
                proc.terminate()
                proc.join()
            code = proc.exitcode
            proc.close()
            if code:
                raise RuntimeError(f"NI process exited with code {code}. {UNCERTAIN if confirmed else ''}")

"""Small Windows NI-DAQmx C interface for the bare USB-4431 check only.

Signatures and constants follow NI's installed NIDAQmx.h. No reset, analog
output, or excitation enable entry points. Nothing loads the DLL on import.
"""

import ctypes as ct
from dataclasses import dataclass
import os
from pathlib import Path

import numpy as np

from .capture import COUNT, RATE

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
    def __init__(self, library=None):
        if library is None:
            if os.name != "nt":
                raise OSError("The native hardware check requires Windows and NI-DAQmx.")
            path = Path(os.environ["SystemRoot"]) / "System32" / "nicaiu.dll"
            if not path.is_file():
                raise OSError("NI-DAQmx library missing. Install NI-DAQmx and restart Windows.")
            library = ct.WinDLL(str(path), use_last_error=True)
        self.dll = library
        for key, args in SIGNATURES.items():
            function = getattr(library, "DAQmx" + key)
            function.restype = I
            function.argtypes = args

    def call(self, key, *args):
        status = getattr(self.dll, "DAQmx" + key)(*args)
        if not status:
            return
        # Stop on warnings as well. Do not silently accept a coerced configuration.
        buf = ct.create_string_buffer(4096)
        if status < 0:
            self.dll.DAQmxGetExtendedErrorInfo(buf, len(buf))
        if not buf.value:
            self.dll.DAQmxGetErrorString(status, buf, len(buf))
        detail = buf.value.decode(errors="replace").strip()
        if status == -200090:
            detail = ("A DAQmx component could not load in this process. "
                      "Check Self-Test in NI MAX, then relaunch Spectral Lab from Windows. "
                      "If both fail, check the NI installation.")
        raise RuntimeError(f"DAQmx{key} ({status}). {detail}")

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

    def snapshot(self, device):
        """Two seconds of AC voltage, no sensor power. Always release the task."""
        self.validate(device)
        names = [f"{device.name}/ai{i}".encode("ascii") for i in range(4)]
        handle = HANDLE()
        try:
            self.call("CreateTask", b"", ct.byref(handle))
            for ch in names:
                self.call("CreateAIVoltageChan", handle, ch, b"", CFG_DEFAULT,
                          -10.0, 10.0, VOLTS, None)
                self.call("SetAIExcitSrc", handle, ch, NONE)
                self.call("SetAICoupling", handle, ch, AC)
            self.call("CfgSampClkTiming", handle, b"", RATE, RISING, FINITE, COUNT)
            self.call("TaskControl", handle, COMMIT)
            for ch in names:
                if (self.number("GetAIExcitSrc", handle, ch, kind=I) != NONE
                        or self.number("GetAICoupling", handle, ch, kind=I) != AC):
                    raise RuntimeError("Cannot verify AC coupling and excitation off.")
            rate = self.number("GetSampClkRate", handle, kind=D)
            if not np.isfinite(rate) or rate <= 0:
                raise ValueError("Invalid sample rate.")
            data = np.full((4, COUNT), np.nan, dtype=np.float64)
            count = I()
            self.call("ReadAnalogF64", handle, COUNT, 8.0, BY_CHANNEL,
                      data.ctypes.data_as(P(D)), data.size, ct.byref(count), None)
            if count.value != COUNT or not np.isfinite(data).all():
                raise RuntimeError("Incomplete voltage record. Check USB and run Self-Test again.")
            return rate, data
        finally:
            if handle.value:
                self.call("ClearTask", handle)

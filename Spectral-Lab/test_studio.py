"""Offline acquisition and UI acceptance tests. No connections to physical devices."""

from dataclasses import replace
from functools import partial
from itertools import islice
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import MagicMock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import h5py
import numpy as np
from PyQt6.QtTest import QTest

from spectral_lab import ni_stream as ns
from spectral_lab.capture import RATE, save_snapshot
from spectral_lab.live import (BLOCK, Monitor, Trigger, decode, encode, kit,
                               spectrum, validate)
from spectral_lab.recording import Recorder, Replay
from spectral_lab.session import Session
from spectral_lab.studio import Studio, W
from test_hardware import DEV, fake_library


class Analysis(unittest.TestCase):
    def test_calibration_and_profile(self):
        c = kit()
        force = replace(c[0], scale="mV/lbf", sensitivity=25., coupling="AC + IEPE")
        accel = replace(c[1], scale="mV/g", sensitivity=10., grid="104", axis="-X")
        data = encode((force, accel, *c[2:]))
        read = decode(data)
        self.assertEqual(read[0].coupling, "AC")
        self.assertTrue(decode(data, disarm=False)[0].powered)
        self.assertAlmostEqual(.025 * force.factor, 4.4482216152605)
        self.assertAlmostEqual(.01 * accel.factor, 1.)
        self.assertEqual(read[1], accel)
        for value in [None, -1., 0., np.nan, np.inf, True]:
            with self.assertRaises(ValueError):
                validate((replace(force, sensitivity=value), *c[1:]))
        with self.assertRaises(ValueError):
            validate([replace(item, enabled=False) for item in c])

    def test_fft_and_psd_amplitude(self):
        t = np.arange(RATE*5) / RATE
        y = 3 + 2*np.sin(2*np.pi*134*t)
        for df in (1, 2):
            f, rms, count = spectrum(y, RATE, df, 8, False)
            self.assertEqual(count, 8)
            self.assertAlmostEqual(rms.max(), np.sqrt(2))
            self.assertEqual(f[rms.argmax()], 134)
            f, density, _ = spectrum(y, RATE, df, 8, True)
            self.assertAlmostEqual(density.sum() * df, 2.)
        self.assertIsNone(spectrum(y[:80], RATE, 4, 1, True))

    def test_trigger_boundaries_holdoff_and_overload(self):
        m = Monitor(kit(), RATE, Trigger(.1, 50, 500))
        y = np.zeros((4, RATE * 7))
        y[0, 10] = .2  # no valid pretrigger
        y[0, BLOCK-1] = -.3
        y[0, BLOCK+50] = .25
        y[0, 3*BLOCK] = .25  # holdoff
        y[0, RATE*6] = 10.
        events = []
        for i in range(0, y.shape[1], BLOCK):
            events += m.push(i, y[:, i:i+BLOCK])
        self.assertEqual([(e.sample, e.double) for e in events], [(BLOCK-1, True), (RATE*6, False)])
        np.testing.assert_array_equal(events[0].raw, y[:, BLOCK-1-640:BLOCK-1+1280])
        np.testing.assert_array_equal(m.recent(), y[:, -RATE*5:])
        self.assertTrue(m.rail[0])
        with self.assertRaisesRegex(ValueError, "Missing"):
            m.push(m.total+1, y[:, :BLOCK])

    def test_disabled_hammer_skips_trigger(self):
        c = kit()
        m = Monitor((replace(c[0], enabled=False), *c[1:]), RATE, Trigger())
        self.assertIsNone(m.trigger)


def stream_library(bad_current=False, fail_off=False):
    dll = fake_library()
    values = {}
    for key in ("AIExcitSrc", "AICoupling", "AIExcitVoltageOrCurrent", "AIExcitVal"):
        def store(handle, name, val, key=key):
            values[key, name] = val
            return 0

        def read(handle, name, pointer, key=key):
            val = values[key, name]
            if key == "AIExcitVal" and bad_current and val:
                val = .004
            if key == "AIExcitVal" and fail_off and dll.DAQmxStartTask.called:
                val = .0021
            pointer._obj.value = val
            return 0

        getattr(dll, "DAQmxSet"+key).side_effect = store
        getattr(dll, "DAQmxGet"+key).side_effect = read
    for prop in ns.FAULTS:
        getattr(dll, "DAQmxGetRead"+prop+"ChansExist").return_value = 0
    return dll, values


def run_driver(power=True, bad_current=False, fault=False, stop_early=False, fail_off=False):
    dll, values = stream_library(bad_current, fail_off)
    if fault:
        def inject(handle, target):
            target._obj.value = 1
            return 0
        dll.DAQmxGetReadOverloadedChansExist.side_effect = inject
        dll.DAQmxGetReadOverloadedChans.return_value = 0

    stop = Event()
    events = []

    def send(event):
        events.append(event)
        if event[0] == "block" or (stop_early and event[0] == "status"):
            stop.set()

    modes = ("AC + IEPE" if power else "AC", "DC", "AC", "AC")
    driver = ns.StreamDriver(dll)
    with patch.object(ns, "SETTLE_SECONDS", int(stop_early)):
        driver.stream(DEV, modes, (0,) if power else (), stop, send)
    return dll, events, values


def passive_worker(device, modes, confirmed, stop, writer):
    # The child uses fake DLL functions, but the Windows pipe and stop event are real.
    dll = fake_library()
    dll.DAQmxGetReadOverloadedChansExist.return_value = -200452
    real = ns.StreamDriver
    with patch.object(ns, "StreamDriver", lambda: real(dll)), patch.object(ns, "SETTLE_SECONDS", 0):
        ns._worker(device, modes, confirmed, stop, writer)


def open_worker(device, modes, confirmed, stop, writer, *, fail_off):
    # Exercise the first-read fault and the subsequent shutdown independently.
    dll, _ = stream_library(fail_off=fail_off)

    def opened(handle, target):
        target._obj.value = 1
        return 0

    def report(handle, target, size):
        target.value = b"Dev1/ai2"
        return 0

    dll.DAQmxGetReadOpenCurrentLoopChansExist.side_effect = opened
    dll.DAQmxGetReadOpenCurrentLoopChans.side_effect = report
    driver = ns.StreamDriver(dll)
    with patch.object(ns, "StreamDriver", lambda: driver), patch.object(ns, "SETTLE_SECONDS", 0):
        ns._worker(device, modes, confirmed, stop, writer)


def accel_session():
    channels = tuple(replace(c, enabled=c.index == 2,
                             coupling="AC + IEPE" if c.index == 2 else "AC") for c in kit())
    return Session("USB-4431", channels, None, device=DEV, confirmed=(2,))


class Hardware(unittest.TestCase):
    def test_ai2_open_fault_and_shutdown_are_independent(self):
        for fail_off in (False, True):
            with self.subTest(fail_off=fail_off):
                job = accel_session()
                with patch.object(ns, "_worker", partial(open_worker, fail_off=fail_off)):
                    job.run()
                self.assertIsNone(job.latest)
                self.assertIn("NI open circuit reported on Dev1/ai2", job.error)
                self.assertEqual(job.iepe_off, () if fail_off else (2,))
                self.assertEqual(job.error.count(ns.UNCERTAIN), int(fail_off))
                if fail_off:
                    self.assertIn("AI2 did not report zero excitation", job.error)

    def test_missing_or_wrong_shutdown_readback_stays_unconfirmed(self):
        for events in ([], [("iepe_off", (0,))]):
            job = accel_session()
            with patch("spectral_lab.session.messages", return_value=(e for e in events)):
                job.run()
            self.assertIn(ns.UNCERTAIN, job.error)
            self.assertFalse(job.iepe_off)

    def test_native_stream_pipe_stop_and_unsupported_diagnostic(self):
        stop = Event()
        events = []
        with patch.object(ns, "_worker", passive_worker):
            for tag, payload in ns.messages(DEV, ("AC",)*4, (), stop):
                events.append(tag)
                if tag == "unavailable":
                    self.assertEqual(payload, "overload")
                if tag == "block":
                    stop.set()
                    start, raw = payload
                    self.assertEqual(start, (events.count("block")-1)*BLOCK)
                    self.assertEqual(len(raw), 4*BLOCK)
        self.assertEqual(events[:3], ["ready", "unavailable", "block"])

    def test_passive_and_active_shutdown(self):
        passive, steps, _ = run_driver(False)
        passive.DAQmxSetAIExcitVal.assert_not_called()
        self.assertEqual([e[0] for e in steps], ["ready", "block"])
        self.assertEqual(len(steps[1][1][1]), 4*BLOCK)
        dll, steps, state = run_driver()
        self.assertEqual(steps[-1], ("iepe_off", (0,)))
        self.assertEqual([call.args[1:] for call in dll.DAQmxSetAIExcitVal.call_args_list],
                         [(b"Dev1/ai0", 0.), (b"Dev1/ai0", .0021), (b"Dev1/ai0", 0.)])
        self.assertEqual(dll.DAQmxClearTask.call_count, 3)
        self.assertEqual(state["AIExcitSrc", b"Dev1/ai0"], ns.NONE)
        self.assertEqual(state["AIExcitVal", b"Dev1/ai0"], 0)
        self.assertFalse(any("Write" in call[0] or "AO" in call[0] for call in dll.mock_calls))

    def test_stop_while_settling(self):
        dll, events, state = run_driver(stop_early=True)
        self.assertEqual(events[-1], ("iepe_off", (0,)))
        dll.DAQmxStartTask.assert_not_called()
        self.assertEqual(state["AIExcitVal", b"Dev1/ai0"], 0.)

    def test_requires_explicit_confirmation_and_readback(self):
        dll = fake_library()
        with self.assertRaisesRegex(ValueError, "confirmation"):
            ns.StreamDriver(dll).stream(DEV, ("AC + IEPE",)*4, (), Event(), MagicMock())
        dll.DAQmxCreateTask.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "2.1 mA"):
            run_driver(bad_current=True)
        with self.assertRaisesRegex(RuntimeError, "overload"):
            run_driver(fault=True)
        with self.assertRaisesRegex(RuntimeError, "shutdown unconfirmed"):
            run_driver(fail_off=True)


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "capture.h5"

    def test_record_and_replay(self):
        # Feed the same block path at full speed during tests.
        job = Session("Simulation", kit(), Trigger(), path=self.path)
        job.timed = lambda blocks, rate: islice(blocks, 60)
        job.run()
        self.assertIsNone(job.error)
        self.assertEqual(job.latest.counts, (3, 1))
        with h5py.File(self.path) as h:
            self.assertTrue(h.attrs["complete"])
            self.assertEqual(h.attrs["saved_samples"], 60 * BLOCK)
            self.assertEqual(h.attrs["source"], "Simulation")
            self.assertEqual(set(h["flight_001/channels"]), {"AI0", "AI1"})
            np.testing.assert_array_equal(h["flight_001/impacts"][:, 1], [0, 0, 1])
        replay = Session("Replay", kit(), Trigger(), replay=self.path)
        replay.timed = lambda blocks, rate: blocks
        replay.run()
        self.assertIsNone(replay.error)
        self.assertEqual(replay.latest.total, 60 * BLOCK)
        self.assertEqual(replay.latest.counts, (3, 1))
        np.testing.assert_array_equal(replay.latest.raw[:2], job.latest.raw[:2])
        with self.assertRaises(FileExistsError):
            Recorder(self.path, kit(), RATE, "Simulation", "Sim", None, 0, "test")

    def test_partial_file_and_clock_rejected(self):
        writer = Recorder(self.path, kit(), RATE, "Simulation", "Sim", None, 0, "test")
        with self.assertRaisesRegex(ValueError, "discontinuity"):
            writer.append(1, np.zeros((4, BLOCK)), [])
        writer.close(False)
        with self.assertRaisesRegex(ValueError, "completed"):
            Replay(self.path)

    def test_bare_record_preserves_volts(self):
        data = np.arange(RATE * 8).reshape(4, -1) / 100000
        save_snapshot(self.path, DEV.name, RATE, data)
        job = Session("Replay", kit(), Trigger(), replay=self.path)
        job.timed = lambda blocks, rate: blocks
        job.run()
        self.assertIsNone(job.error)
        np.testing.assert_array_equal(job.latest.raw, data)
        self.assertEqual(job.latest.counts, (0, 0))
        self.assertEqual(job.latest.channels[0].units, "V")


class Desktop(unittest.TestCase):
    def setUp(self):
        self.app = W.QApplication.instance() or W.QApplication([])
        self.w = Studio()
        self.addCleanup(self.cleanup)
        self.w.show()

    def cleanup(self):
        if self.w.scope.worker:
            self.w.scope.stop_run()
            self.w.scope.worker.wait(5000)
            self.app.processEvents()
        self.w.close()

    def test_setup_scope_and_stop(self):
        setup = self.w.profile
        c = setup.columns[0]
        c.scale.setCurrentText("mV/lbf")
        self.w.acquire.click()
        self.assertIn("sensitivity", setup.info.text())
        c.sensitivity.setText("50")
        self.w.acquire.click()
        view = self.w.scope
        self.assertEqual(view.metrics[0][1].text(), "N")
        view.volts.click()
        self.assertEqual(view.metrics[0][1].text(), "V")
        view.start.click()
        self.assertFalse(self.w.setup.isEnabled())
        QTest.qWait(350)
        self.assertTrue(view.worker.isRunning())
        view.stop.click()
        QTest.qWait(250)
        self.assertIsNone(view.worker)
        self.assertTrue(self.w.setup.isEnabled())
        self.assertTrue(view.current.total > 0)

    def test_hardware_requires_selection_and_confirmation(self):
        self.w.profile.columns[0].coupling.setCurrentText("AC + IEPE")
        self.w.acquire.click()
        view = self.w.scope
        view.source.setCurrentText("USB-4431")
        self.assertFalse(view.start.isEnabled())
        view.device.addItem("Test", DEV)
        view.controls()
        with patch.object(view, "confirm", return_value=None) as dialog:
            view.start.click()
            dialog.assert_called_once()
            self.assertIsNone(view.worker)

    def test_fault_ui_shows_only_acknowledged_driver_readback(self):
        view = self.w.scope
        for off in ((), (2,)):
            job = accel_session()
            job.error = "NI open circuit reported on Dev1/ai2."
            job.iepe_off = off
            if not off:
                job.error += " " + ns.UNCERTAIN
            view.worker = job
            view.finished()
            message = view.status.text()
            self.assertIn("open circuit", message)
            self.assertEqual("0 mA) on AI2" in message, bool(off))
            self.assertEqual(ns.UNCERTAIN in message, not off)


if __name__ == "__main__":
    unittest.main()

"""Test the Windows hardware workflow without accessing any NI device."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import h5py
import numpy as np

from spectral_lab import ni_windows as ni
from spectral_lab.capture import COUNT, RATE

os.environ["QT_QPA_PLATFORM"] = "offscreen"

DEV = ni.Device("Dev1", "NI USB-4431", False, 7)


def fake_library():
    dll = MagicMock()
    for key in ni.SIGNATURES:
        getattr(dll, "DAQmx" + key).return_value = 0

    def text(value):
        def fill(*args):
            args[-2].value = value
            return 0
        return fill

    def scalar(value):
        def fill(*args):
            args[-1]._obj.value = value
            return 0
        return fill

    def read(handle, count, timeout, layout, pointer, total, actual, reserved):
        data = np.ctypeslib.as_array(pointer, shape=(total,)).reshape(4, count)
        data[:] = np.arange(4)[:, None] + 0.125
        actual._obj.value = count
        return 0

    dll.DAQmxGetSysDevNames.side_effect = text(b"Dev1")
    dll.DAQmxGetDevProductType.side_effect = text(b"NI USB-4431")
    dll.DAQmxGetDevSerialNum.side_effect = scalar(7)
    dll.DAQmxGetDevAIPhysicalChans.side_effect = text(b"Dev1/ai0, Dev1/ai1, Dev1/ai2, Dev1/ai3")
    dll.DAQmxCreateTask.side_effect = scalar(123)
    dll.DAQmxGetAIExcitSrc.side_effect = scalar(ni.NONE)
    dll.DAQmxGetAICoupling.side_effect = scalar(ni.AC)
    dll.DAQmxGetSampClkRate.side_effect = scalar(RATE)
    dll.DAQmxReadAnalogF64.side_effect = read
    return dll


class WindowsDriver(unittest.TestCase):
    def setUp(self):
        self.dll = fake_library()
        self.driver = ni.Driver(self.dll)

    def test_transfer(self):
        self.assertEqual(self.driver.devices(), [DEV])
        self.dll.DAQmxCreateTask.assert_not_called()
        self.driver.self_test(DEV)
        self.dll.DAQmxSelfTestDevice.assert_called_once_with(b"Dev1")
        rate, data = self.driver.snapshot(DEV)
        self.assertEqual(rate, RATE)
        self.assertEqual(data.shape, (4, COUNT))
        for i, trace in enumerate(data):
            np.testing.assert_array_equal(trace, np.full(COUNT, i + 0.125))
        self.assertEqual([call.args[1:] for call in self.dll.DAQmxSetAIExcitSrc.call_args_list],
                         [(f"Dev1/ai{i}".encode(), ni.NONE) for i in range(4)])
        self.assertEqual(self.dll.DAQmxGetAIExcitSrc.call_count, 4)
        self.assertEqual(self.dll.DAQmxGetAICoupling.call_count, 4)
        self.dll.DAQmxClearTask.assert_called_once()
        self.assertFalse(any("Write" in name or "AO" in name or "Reset" in name
                             for name in ni.SIGNATURES))

    def test_wrong_unit_or_identity_change(self):
        for device in (ni.Device("Dev1", DEV.product, True, 7),
                       ni.Device("Dev1", DEV.product, False, 8),
                       ni.Device("Dev1", "USB-4432", False, 7)):
            with self.assertRaises(ValueError):
                self.driver.self_test(device)
            with self.assertRaises(ValueError):
                self.driver.snapshot(device)
        self.dll.DAQmxCreateTask.assert_not_called()
        self.dll.DAQmxSelfTestDevice.assert_not_called()

    def test_readback_failure_releases_task(self):
        self.dll.DAQmxGetAIExcitSrc.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "excitation off"):
            self.driver.snapshot(DEV)
        self.dll.DAQmxReadAnalogF64.assert_not_called()
        self.dll.DAQmxClearTask.assert_called_once()

    def test_incomplete_data_rejected(self):
        self.dll.DAQmxReadAnalogF64.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            self.driver.snapshot(DEV)
        self.dll.DAQmxClearTask.assert_called_once()

    def test_channel_range_and_missing_input(self):
        def channels(name, result, size):
            result.value = b"Dev1/ai0:3"
            return 0
        self.dll.DAQmxGetDevAIPhysicalChans.side_effect = channels
        self.driver.validate(DEV)
        self.dll.DAQmxGetDevAIPhysicalChans.side_effect = None
        with self.assertRaisesRegex(ValueError, "AI0 through AI3"):
            self.driver.validate(DEV)
        self.dll.DAQmxCreateTask.assert_not_called()

    def test_driver_error_preserves_code(self):
        self.dll.DAQmxGetSysNIDAQMajorVersion.return_value = -200090
        with self.assertRaisesRegex(RuntimeError, "-200090.*NI MAX"):
            self.driver.version()
        self.dll.DAQmxCreateTask.assert_not_called()

    def test_warning_stops_read(self):
        self.dll.DAQmxTaskControl.return_value = 200001
        with self.assertRaisesRegex(RuntimeError, "200001"):
            self.driver.snapshot(DEV)
        self.dll.DAQmxReadAnalogF64.assert_not_called()
        self.dll.DAQmxClearTask.assert_called_once()


class Panel(unittest.TestCase):
    def setUp(self):
        from spectral_lab import bench_ui
        self.app = bench_ui.W.QApplication.instance() or bench_ui.W.QApplication([])
        self.module = bench_ui
        self.driver = MagicMock()
        self.driver.snapshot.return_value = RATE, np.zeros((4, COUNT))
        self.dq = patch.object(bench_ui, "Driver", return_value=self.driver)
        self.dq.start()
        self.addCleanup(self.dq.stop)
        self.scanner = patch.object(bench_ui, "inventory", return_value=("26.8.1", [DEV]))
        self.query = self.scanner.start()
        self.addCleanup(self.scanner.stop)
        self.panel = bench_ui.HardwareCheck()
        self.addCleanup(self.panel.close)
        self.panel.show()
        self.wait()

    def wait(self):
        from PyQt6.QtTest import QTest
        for _ in range(200):
            QTest.qWait(10)
            if self.panel.job is None:
                return
        self.fail("Worker timed out")

    def test_self_test_before_capture_and_save(self):
        view = self.panel
        self.assertFalse(view.test.isEnabled())
        self.assertFalse(view.capture.isEnabled())
        view.empty.click()
        self.assertFalse(view.capture.isEnabled())
        view.test.click()
        self.wait()
        self.driver.self_test.assert_called_once_with(DEV)
        self.assertTrue(view.capture.isEnabled())
        view.capture.click()
        self.wait()
        self.driver.snapshot.assert_called_once_with(DEV)
        self.assertTrue(view.save.isEnabled())
        self.assertEqual(view.tabs.currentIndex(), 1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.h5"
            with patch.object(self.module.W.QFileDialog, "getSaveFileName",
                              return_value=(str(path), "")):
                view.save.click()
            with h5py.File(path) as src:
                self.assertEqual(src.attrs["device"], "Dev1")
                self.assertFalse(src.attrs["iepe"])
                self.assertEqual(src["flight_001/metadata"].attrs["date"], view.record[1])
                self.assertEqual(src["flight_001/channels/AI3/data"].shape, (COUNT,))
        view.empty.click()
        self.assertFalse(view.capture.isEnabled())
        view.empty.click()
        self.assertFalse(view.capture.isEnabled())

    def test_failed_test_prevents_read(self):
        self.driver.self_test.side_effect = RuntimeError("Device disconnected")
        self.panel.empty.click()
        self.panel.test.click()
        self.wait()
        self.assertFalse(self.panel.capture.isEnabled())
        self.assertIn("disconnected", self.panel.events.toPlainText())
        self.driver.snapshot.assert_not_called()

    def test_simulated_device_and_scan_failure(self):
        self.query.return_value = "26.8", [ni.Device("Demo", DEV.product, True, 0)]
        self.panel.scan.click()
        self.wait()
        self.assertFalse(self.panel.test.isEnabled())
        self.assertEqual(self.panel.selector.count(), 0)
        self.query.side_effect = RuntimeError("DAQmx error -200090")
        self.panel.scan.click()
        self.wait()
        self.assertIn("-200090", self.panel.events.toPlainText())
        self.assertFalse(self.panel.capture.isEnabled())
        self.driver.snapshot.assert_not_called()

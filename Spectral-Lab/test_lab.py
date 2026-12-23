"""Offline verification. No NI device is accessed, even if one is attached."""

import csv
from importlib.util import find_spec
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace as Obj
import unittest
from unittest.mock import MagicMock

import numpy as np
import h5py

from spectral_lab.capture import acquire, COUNT, save_snapshot
from spectral_lab.impact import estimate, Run, Hit, RATE, SAMPLES, TIPS
from spectral_lab.nastran import project, parse_dof
from spectral_lab.storage import load_run, save_run, export_csv

os.environ["QT_QPA_PLATFORM"] = "offscreen"


def demo():
    run = Run()
    for i in range(6):
        run.add(double=i == 2)
    return run


class Spectra(unittest.TestCase):
    def test_known_delay_gain_and_phase(self):
        records = np.zeros((5, 3, 256))
        records[:, 0, 5] = np.arange(1, 6)
        records[:, 1, 8] = 2 * records[:, 0, 5]
        records[:, 2, 5] = -records[:, 0, 5]
        result = estimate(records, 256)
        np.testing.assert_allclose(result.h1[0, 1:], 2*np.exp(-6j*np.pi*np.arange(1, 129)/256))
        np.testing.assert_allclose(result.h1[1, 1:], -1)
        np.testing.assert_allclose(result.coherence[:, 1:], 1)
        self.assertTrue(np.isnan(result.h1[:, 0]).all())

    def test_ratio_of_sums_not_average_of_ratios(self):
        records = np.zeros((2, 2, 8))
        records[:, 0, 0] = [1, 3]
        records[:, 1, 0] = [2, 1]
        result = estimate(records, 800)
        self.assertAlmostEqual(result.h1[0, 1], 0.5)
        self.assertAlmostEqual(result.coherence[0, 1], 0.5)

    def test_empty_and_undefined(self):
        self.assertIsNone(Run().estimate())
        run = Run()
        run.add()
        self.assertTrue(np.isnan(run.estimate().coherence).all())
        self.assertTrue(np.isnan(estimate(np.zeros((3, 2, 32)), 100).h1).all())
        with self.assertRaises(ValueError):
            estimate(np.full((2, 2, 32), np.nan), 100)

    def test_demo_modes(self):
        result = demo().estimate()
        self.assertEqual(result.frequency[1], 0.5)
        for target in (72, 288, 648):
            band = abs(result.frequency - target) < 10
            peaks = result.frequency[band][np.argmax(abs(result.h1[:, band]), axis=1)]
            np.testing.assert_allclose(peaks, target, atol=0.5)
            self.assertTrue((result.coherence[:, target * 2] > 0.999).all())

    def test_pulse_quality_and_band(self):
        for tip in TIPS:
            r = Run(tip)
            r.add()
            r.add(double=True)
            self.assertEqual(r.hits[1].issue, "Double hit")
            self.assertFalse(r.hits[1].included)
            self.assertEqual(r.estimate().count, 1)
            self.assertEqual(np.isnan(r.estimate().h1[0, 648*2]), tip == "Soft")
        self.assertEqual(Hit(np.zeros((3, SAMPLES))).issue, "Weak hit")

    def test_manual_review(self):
        r = demo()
        self.assertEqual(r.estimate().count, 5)
        r.hits[0].included = False
        self.assertEqual(r.estimate().count, 4)
        for hit in r.hits:
            hit.included = False
        self.assertIsNone(r.estimate())


class Files(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "run.h5"

    def test_replay(self):
        run = demo()
        run.hits[-1].included = False
        save_run(self.path, run)
        copy = load_run(self.path)
        self.assertEqual(copy.tip, run.tip)
        self.assertEqual(copy.created, run.created)
        self.assertEqual(copy.estimate().count, 4)
        self.assertEqual(copy.hits[2].issue, "Double hit")
        for original, replay in zip(run.hits, copy.hits, strict=True):
            np.testing.assert_array_equal(original.data, replay.data)
        np.testing.assert_array_equal(run.estimate().h1, copy.estimate().h1)

    def test_invalid_channel(self):
        save_run(self.path, demo())
        with h5py.File(self.path, "r+") as f:
            f["flight_001/channels/AI0"].attrs["units"] = "lbf"
        with self.assertRaises(ValueError):
            load_run(self.path)

    def test_complex_export(self):
        r = Run()
        r.add()
        path = self.path.with_suffix(".csv")
        export_csv(path, r)
        with path.open() as f:
            row = next(csv.DictReader(f))
        self.assertEqual(row["coherence"], "")
        self.assertEqual(row["response_dof"], "102+Z")
        z = complex(float(row["H1_real_g_per_N"]), float(row["H1_imag_g_per_N"]))
        self.assertEqual(z, r.estimate().h1[0, 1])

    def test_voltage_is_separate(self):
        save_snapshot(self.path, "TEST", RATE, np.zeros((4, COUNT)))
        with h5py.File(self.path) as f:
            self.assertEqual(f["flight_001/channels/AI3"].attrs["units"], "V")
        with self.assertRaises(ValueError):
            load_run(self.path)
        with self.assertRaises(FileExistsError):
            save_snapshot(self.path, "TEST", RATE, np.zeros((4, COUNT)))

    @unittest.skipUnless(find_spec("spectral_edge"), "Optional SpectralEdge checkout")
    def test_edge_loader(self):
        from spectral_edge.utils.hdf5_loader import HDF5FlightDataLoader
        run = demo()
        save_run(self.path, run)
        with HDF5FlightDataLoader(str(self.path)) as reader:
            self.assertEqual(len(reader.get_flight_keys()), 6)
            for i, hit in enumerate(run.hits, 1):
                for j, trace in enumerate(hit.data):
                    record = reader.load_channel_data(f"flight_{i:03d}", f"AI{j}")
                    np.testing.assert_array_equal(record["data_full"], trace)
                    self.assertEqual(record["sample_rate"], RATE)
                    self.assertAlmostEqual(record["time_full"][0], -0.05)


class Daq(unittest.TestCase):
    def test_voltage_only(self):
        driver = MagicMock()
        task = driver.Task.return_value.__enter__.return_value
        task.timing.samp_clk_rate = 12801
        task.read.return_value = np.zeros((4, COUNT))
        device = Obj(name="Dev3", product_type="NI USB-4431", dev_is_simulated=False)
        rate, data = acquire(device, driver)
        self.assertEqual(rate, 12801)
        self.assertEqual(data.shape, (4, COUNT))
        ai = task.ai_channels.add_ai_voltage_chan
        self.assertEqual([c.args[0] for c in ai.call_args_list],
                         [f"Dev3/ai{i}" for i in range(4)])
        self.assertEqual(ai.return_value.ai_excit_src, driver.constants.ExcitationSource.NONE)
        self.assertEqual(ai.return_value.ai_coupling, driver.constants.Coupling.AC)
        self.assertFalse(task.ao_channels.mock_calls)
        task.write.assert_not_called()
        driver.Task.return_value.__exit__.assert_called_once()

    def test_wrong_device(self):
        driver = MagicMock()
        for name, sim in (("USB-4431", True), ("USB-4432", False)):
            with self.assertRaises(ValueError):
                acquire(Obj(product_type=name, dev_is_simulated=sim), driver)
        driver.Task.assert_not_called()

    def test_partial_read(self):
        driver = MagicMock()
        task = driver.Task.return_value.__enter__.return_value
        task.timing.samp_clk_rate = RATE
        task.read.return_value = np.zeros((4, COUNT - 1))
        with self.assertRaises(ValueError):
            acquire(Obj(name="D", product_type="USB-4431", dev_is_simulated=False), driver)
        driver.Task.return_value.__exit__.assert_called_once()


class Model(unittest.TestCase):
    def test_projection(self):
        model = Obj(nodes={101: Obj(Cd=lambda: 0, get_position=lambda: [1, 0, 0]),
                           102: Obj(Cd=lambda: 0, get_position=lambda: [2, 0, 0])})
        eig = Obj(node_gridtype=[[102, 1], [101, 1]], data=np.arange(24).reshape(2, 2, 6))
        xyz, phi = project(model, ["101-Z", "102+Y"], eig)
        np.testing.assert_array_equal(xyz[:, 0], [1, 2])
        np.testing.assert_array_equal(phi, [[-8, 1], [-20, 13]])
        with self.assertRaises(ValueError):
            project(model, ["103+Z"], eig)
        eig.node_gridtype = [[102, 1], [102, 1]]
        with self.assertRaises(ValueError):
            project(model, ["102+X"], eig)

    def test_nonbasic_or_invalid_dof(self):
        with self.assertRaises(ValueError):
            project(Obj(nodes={2: Obj(Cd=lambda: 17)}), ["2+Y"])
        with self.assertRaises(ValueError):
            parse_dof("2RX")

    @unittest.skipUnless(find_spec("pyNastran"), "Optional pyNastran dependency")
    def test_actual_punch(self):
        from pyNastran.bdf.bdf import BDF
        model = BDF(debug=None)
        model.read_bdf(str(Path(__file__).parent / "examples/beam.pch"), punch=True)
        xyz, _ = project(model, ["101+Z", "102+Z", "103+Z"])
        np.testing.assert_allclose(xyz[:, 0], [0.23, 0.41, 0.78])


class Interface(unittest.TestCase):
    def test_review_controls(self):
        from spectral_lab.__main__ import C, W, Workbench
        app = W.QApplication.instance() or W.QApplication([])
        window = Workbench()
        window.show()
        app.processEvents()
        self.assertEqual(window.frf.result.count, 5)
        window.table.item(0, 0).setCheckState(C.Qt.CheckState.Unchecked)
        self.assertEqual(window.frf.result.count, 4)
        window.double_button.click()
        self.assertEqual(window.views.currentWidget(), window.record)
        self.assertEqual(window.frf.result.count, 4)
        self.assertIn("Double hit", window.record.note.text())
        window.can_replace = lambda: False
        window.tip.setCurrentText("Hard")
        self.assertEqual(window.tip.currentText(), "Medium")
        window.can_replace = lambda: True
        window.tip.setCurrentText("Hard")
        self.assertEqual(window.run.tip, "Hard")
        self.assertFalse(window.csv_button.isEnabled())
        window.add_button.click()
        self.assertTrue(window.csv_button.isEnabled())
        self.assertTrue(np.isnan(window.frf.result.coherence).all())
        window.close()


if __name__ == "__main__":
    unittest.main()

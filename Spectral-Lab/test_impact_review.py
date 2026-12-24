"""Offline review regression tests. No driver or physical DAQ required."""

import csv
from dataclasses import replace
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import h5py
import numpy as np
from PyQt6.QtTest import QTest

from spectral_lab.capture import RATE
from spectral_lab.impact_review import Rules, assess, crossing, load_review, scan
from spectral_lab.live import BLOCK, HitEvent, Trigger, kit
from spectral_lab.recording import Recorder
from spectral_lab.session import Session
from spectral_lab.studio import Studio, W

CHECKOUT = Path(__file__).parent / "hammer-checkout-01.h5"
PRE = RATE // 20
PULSE = np.hanning(27)


def strike(amplitude=1., second=0., delay=756, rules=Rules(), rail=None, flag=False):
    raw = np.zeros((4, PRE + BLOCK))
    raw[0, PRE-2:PRE+25] = amplitude * PULSE
    raw[0, PRE-2+delay:PRE+25+delay] = second * PULSE
    if rail is not None:
        raw[rail, -10] = -9.91
    return assess(HitEvent(5000, flag, PRE, raw), RATE, kit(), rules)


class Quality(unittest.TestCase):
    def test_double_below_trigger_and_inverse_polarity(self):
        for sign in (-1, 1):
            s = strike(.5 * sign, .07 * sign)
            self.assertFalse(s.event.double)
            self.assertIn("Double hit", s.reasons)
            self.assertAlmostEqual(s.ratio_pct, 14)
            self.assertAlmostEqual((s.secondary-s.peak)*1000/RATE, 59.0625)
            self.assertFalse(s.accepted)
            self.assertTrue(strike(.5 * sign, .07 * sign, rules=Rules(secondary_pct=15)).accepted)
            self.assertTrue(strike(sign, flag=True).accepted)  # ignore coarse trigger flags

    def test_contact_separation_ratio_and_primary_order(self):
        for delay in (40, 128, 756, 1200):
            for ratio in (.08, .10, .14, .40, 1.3):
                with self.subTest(delay=delay, ratio=ratio):
                    s = strike(second=ratio, delay=delay, rules=Rules(bandwidth_hz=0))
                    self.assertEqual(s.accepted, ratio < .10)
                    self.assertEqual(s.peak, PRE+11)
                    self.assertAlmostEqual(s.ratio_pct, ratio*100)

    def test_weak_overload_disabled_and_spike(self):
        self.assertIn("Weak hit", strike(.15).reasons)
        for channel in (0, 1):
            s = strike(rail=channel)
            self.assertFalse(s.accepted)
            self.assertIn(f"AI{channel} near rail", s.faults)
            with self.assertRaises(ValueError):
                s.decide(True)
        self.assertTrue(strike(rail=3).accepted)
        raw = np.zeros((4, PRE+BLOCK))
        raw[0, PRE] = 1.
        s = assess(HitEvent(850, False, PRE, raw), RATE, kit())
        self.assertIn("Spike", s.faults)
        raw[0, PRE:] = np.nan
        with self.assertRaises(ValueError):
            assess(s.event, RATE, kit())

    def test_noise_and_contamination(self):
        s = strike()
        s.event.raw[0, 20:40] = .15
        self.assertIn("Pretrigger activity", assess(s.event, RATE, kit()).reasons)
        s.event.raw[0, :PRE] = .15 * (-1.)**np.arange(PRE)
        self.assertIn("Low SNR", assess(s.event, RATE, kit()).reasons)

    def test_band_and_interpolated_width(self):
        self.assertAlmostEqual(strike().width_ms, 13*1000/RATE)
        self.assertIn("Narrow band", strike(rules=Rules(bandwidth_hz=2400)).warnings)
        self.assertTrue(strike(rules=Rules(bandwidth_hz=0)).accepted)
        x = np.array([10., 20., 30.])
        self.assertEqual(crossing(x, np.array([-8., -12., -7.])), 15.)
        self.assertIsNone(crossing(x, np.zeros(3)))
        self.assertEqual(crossing(x, np.full(3, -11.)), 0.)
        for kwargs in (dict(secondary_pct=0), dict(bandwidth_hz=-1), dict(minimum_v=np.nan)):
            with self.assertRaises(ValueError):
                Rules(**kwargs)


class Recording(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.h5"
        self.review = self.path.with_suffix(".review.json")

    def simulate(self, rules=Rules()):
        job = Session("Simulation", kit(), Trigger(), path=self.path, rules=rules)
        job.timed = lambda blocks, rate: islice(blocks, 60)
        job.run()
        self.assertIsNone(job.error)
        return job.latest

    def test_live_replay_saved_limits_and_label_independence(self):
        f = self.simulate()
        self.assertEqual(f.accepted, 2)
        self.assertIn("Double hit", f.quality.reasons)
        with h5py.File(self.path, "r+") as file:
            file["flight_001/impacts"].resize((0, 2))
        result = scan(self.path)
        self.assertEqual([s.accepted for s in result.strikes], [True, True, False])
        self.assertEqual(result.strikes[-1].reasons, f.quality.reasons)
        np.testing.assert_array_equal(result.strikes[-1].db, f.quality.db)

    def test_non_default_rules_survive_recording(self):
        limits = Rules(minimum_v=2., bandwidth_hz=0)
        self.assertEqual(self.simulate(limits).accepted, 0)
        result = scan(self.path)
        self.assertEqual(result.rules, limits)
        self.assertEqual(len(result.accepted), 0)

    def test_override_sidecar_csv_and_changed_data(self):
        self.simulate()
        result = scan(self.path)
        result.strikes[0] = result.strikes[0].decide(False)
        result.strikes[2] = result.strikes[2].decide(True)
        result.apply(Rules(minimum_v=2.))
        result.save(self.review)
        with self.assertRaises(FileExistsError):
            result.save(self.review)
        restored = load_review(self.review)
        self.assertEqual([s.accepted for s in restored.strikes], [False, False, True])
        self.assertFalse(restored.strikes[2].decide(None).accepted)
        self.assertEqual(restored.rules, result.rules)
        out = self.path.with_suffix(".csv")
        restored.export(out)
        with out.open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[-1]["automatic"], "False")
        self.assertEqual(rows[-1]["accepted"], "True")
        self.assertIn("Double hit", rows[-1]["reasons"])
        self.assertEqual(rows[0]["sha256"], result.fingerprint)
        with h5py.File(self.path, "r+") as file:
            file["flight_001/channels/AI0/data"][0] = .001
        with self.assertRaisesRegex(ValueError, "changed"):
            load_review(self.review)

    def test_reject_wrong_file_and_nonfinite_data(self):
        self.simulate()
        result = scan(self.path)
        result.save(self.review)
        doc = json.loads(self.review.read_text())
        doc["recording"] = "../other.h5"
        self.review.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "beside"):
            load_review(self.review)
        with h5py.File(self.path, "r+") as file:
            file["flight_001/channels/AI0/data"][500] = np.nan
        with self.assertRaisesRegex(ValueError, "Invalid voltage block"):
            scan(self.path)
        with h5py.File(self.path, "r+") as file:
            file.attrs["complete"] = False
        with self.assertRaisesRegex(ValueError, "completed"):
            scan(self.path)

    def test_partial_edges_rearm_and_holdoff_without_stored_triggers(self):
        y = np.zeros((4, 2*RATE))
        for pos in (40, BLOCK-6, 4000, 2*RATE-100):
            y[0, pos:pos+len(PULSE)] = -PULSE
        rec = Recorder(self.path, kit(), RATE, "Simulation", "", None, 0, "")
        rec.append(0, y, [])
        rec.close(True)
        result = scan(self.path)
        self.assertEqual(result.incomplete, 2)
        self.assertEqual(len(result.accepted), 1)
        self.assertLess(result.strikes[0].event.sample, BLOCK)

    def test_no_ai0(self):
        c = kit()
        channels = (replace(c[0], enabled=False), *c[1:])
        rec = Recorder(self.path, channels, RATE, "Simulation", "", None, 0, "")
        rec.append(0, np.zeros((4, BLOCK)), [])
        rec.close(True)
        with self.assertRaisesRegex(ValueError, "AI0"):
            scan(self.path)

    def test_desktop_selection_rescore_and_no_hardware(self):
        self.simulate()
        app = W.QApplication.instance() or W.QApplication([])
        with patch.object(Session, "start", side_effect=AssertionError("Started a task")):
            w = Studio()
            w.show()
            view = w.impacts
            try:
                w.scope.last_capture = self.path
                w.testing.click()
                self.assertTrue(view.job.wait(8000))
                QTest.qWait(100)
                self.assertEqual(view.table.rowCount(), 3)
                view.table.setCurrentCell(2, 0)
                self.assertIn("Double hit", view.reason.text())
                view.zoom.setCurrentIndex(2)
                view.channel.setCurrentIndex(1)
                view.accept.click()
                self.assertEqual(len(view.review.accepted), 3)
                view.reset.click()
                self.assertEqual(len(view.review.accepted), 2)
                view.minimum.setValue(2.)
                self.assertEqual(w.scope.rules.minimum_v, 2.)
                self.assertIsNone(view.median)
                view.table.setCurrentCell(0, 0)
                self.assertEqual(view.zoom.currentIndex(), 0)
                w.acquire.click()
                self.assertIn("Weak hit", w.scope.hits.text())
            finally:
                view.dirty = False
                w.close()
                app.processEvents()


@unittest.skipUnless(CHECKOUT.is_file(), "Local checkout recording unavailable")
class Checkout(unittest.TestCase):
    def test_recorded_pulses_and_rescan_above_rebound(self):
        before = hashlib.sha256(CHECKOUT.read_bytes()).hexdigest()
        result = scan(CHECKOUT)
        self.assertEqual([s.accepted for s in result.strikes], [False] + [True]*5)
        first = result.strikes[0]
        self.assertEqual(first.reasons, ("Double hit",))
        self.assertAlmostEqual(first.ratio_pct, 14., delta=.1)
        self.assertAlmostEqual((first.secondary-first.peak)*1000/result.rate, 59.06, delta=.01)
        self.assertAlmostEqual(np.median([s.band for s in result.accepted]), 561., delta=1.)
        result.apply(Rules(secondary_pct=15))
        self.assertEqual(len(result.accepted), 6)
        high = scan(CHECKOUT, trigger=Trigger(.2))
        self.assertFalse(high.strikes[0].event.double)
        self.assertIn("Double hit", high.strikes[0].reasons)
        self.assertEqual(len(high.accepted), 5)
        low = scan(CHECKOUT, trigger=Trigger(.03))
        self.assertIn("Spike", low.strikes[-1].faults)
        self.assertEqual(len(low.accepted), 5)
        self.assertEqual(hashlib.sha256(CHECKOUT.read_bytes()).hexdigest(), before)


if __name__ == "__main__":
    unittest.main()

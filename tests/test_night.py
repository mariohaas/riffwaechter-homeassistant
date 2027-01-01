import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/riffwaechter"))
from night import update_night, HOUR


class Nights(unittest.TestCase):
    def setUp(self):
        self.state = {"hours": []}
        self.t = 0
        self.kh = 7.65
        self.step("Tag")
        self.step("Nacht")

    @property
    def model(self):
        return self.state["night"]

    def step(self, phase, change=0, dose=0, maintenance=False, hold=False):
        self.kh += change
        self.t += HOUR
        self.state["hours"].append(dict(phase=phase, t=self.t, kh=self.kh,
            dose=dose, flags=[], maintenance=maintenance, learning_hold=hold))
        update_night(self.state, 7.5)

    def cycle(self, delta, day=None, dose=0):
        for i in range(12):
            self.step("Nacht" if i < 11 else "Tag", delta/12, dose/12 if dose is not None else None)
        for i in range(12):
            self.step("Tag" if i < 11 else "Nacht", (-delta if day is None else day)/12)

    def test_return_after_consumption_even_if_compensated(self):
        for _ in range(3):
            self.cycle(.2)
        self.assertEqual(self.model["pattern"], "Ausgeglichener Anstieg")
        self.assertNotIn("level", self.model)
        self.assertEqual(self.model["forecast"]["need"], 0)
        for _ in range(3):
            self.cycle(-.3)
        self.assertEqual(self.model["pattern"], "Verbrauch")
        self.assertEqual(self.model["forecast"]["morning"], 7.35)
        self.assertEqual(self.model["forecast"]["need"], .15)
        self.state = json.loads(json.dumps(self.state))
        self.cycle(.2)
        self.assertEqual(self.model["level"], "Gelb")
        self.assertEqual(self.model["compensation"], "Ausgeglichen")
        self.cycle(.2)
        self.assertEqual(self.model["level"], "Rot")
        self.assertEqual(self.model["reference"], -.3)
        self.assertFalse(self.model["forecast"])
        self.cycle(-.2)
        self.cycle(-.2)
        self.assertNotIn("level", self.model)
        self.assertIn("consuming_since", self.model)

    def test_uncompensated(self):
        self.cycle(.2, day=-.03)
        self.assertEqual(self.model["level"], "Gelb")
        self.assertEqual(self.model["count"], 0)

    def test_dose_explains_rise(self):
        for _ in range(4):
            self.cycle(.1, dose=.4)
        self.assertEqual(self.model["reference"], -.3)
        self.assertEqual(self.model["observed"], .1)
        self.assertNotIn("level", self.model)

    def test_unknown_dose(self):
        for _ in range(3):
            self.cycle(.15, dose=None)
        self.assertEqual(self.model["observed"], .15)
        self.assertIsNone(self.model["reference"])
        self.assertFalse(self.model["forecast"])
        self.assertNotIn("level", self.model)

    def test_single_spike(self):
        for _ in range(3):
            self.cycle(-.2)
        for _ in range(11):
            self.step("Nacht")
        self.step("Tag", .3)
        self.assertNotIn("level", self.model)

    def test_gap_and_maintenance(self):
        self.step("Nacht", maintenance=True)
        self.cycle(.2)
        self.assertFalse(self.model["complete"])
        self.t += HOUR
        self.cycle(.2)
        self.assertFalse(self.model["complete"])
        self.assertNotIn("level", self.model)

    def test_duplicate_dawn(self):
        self.cycle(-.2)
        previous = json.dumps(self.model)
        update_night(self.state, 7.5)
        self.assertEqual(previous, json.dumps(self.model))

    def test_transition_nights_remain_observable_without_training(self):
        for _ in range(3):
            self.cycle(-.3)
        self.assertEqual(self.model["reference"], -.3)
        old_count = self.model["count"]
        for _ in range(2):
            for i in range(12):
                self.step("Nacht" if i < 11 else "Tag", .2/12, hold=True)
            for i in range(12):
                self.step("Tag" if i < 11 else "Nacht", -.2/12, hold=True)
        self.assertEqual(self.model["level"], "Rot")
        self.assertEqual(self.model["count"], old_count)
        self.assertEqual(self.model["reference"], -.3)
        self.assertFalse(self.model["forecast"])

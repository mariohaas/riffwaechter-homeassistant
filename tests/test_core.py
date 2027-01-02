import json
import unittest

import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components/riffwaechter"))
from core import balance, evaluate, pattern, reference, sample_time, HOUR, DAY


class Core(unittest.TestCase):
    def setUp(self):
        self.s = {}
        self.cfg = {"sources": [{"key": "pump", "kind": "dkh"}]}
        self.t, self.kh, self.meter = 0, 8, 0
        for _ in range(14):
            self.tick()

    def tick(self, use=.05, dose=.05, **kw):
        self.t += HOUR
        self.kh += dose - use
        self.meter += dose
        point = dict(t=self.t, kh=self.kh, meters={"pump": self.meter},
                     phase="Tag", ph=8.1, co2=550)
        evaluate(self.s, {**point, **kw}, self.cfg)
        return self.s["hours"][-1]

    def test_reference_switch(self):
        row = self.tick(ph_source="rm", ph=7.8, aw_ph=8.1)
        self.assertIsNotNone(row["expected"])
        self.assertIsNone(row["ph_delta"])
        for _ in range(7):
            row = self.tick(ph_source="rm", ph=7.8, aw_ph=8.1)
        self.assertEqual(row["ph_delta"], 0)
        self.assertEqual(self.s["references"]["Tag"]["ph"][0], 7.8)
        self.assertIsNone(self.tick(ph_source="rm2", ph=8.2)["ph_delta"])

    def test_tank_source(self):
        from core import tank_reading
        history = [dict(t=3590, ph=8.1, rm_source="rm", rm_ph=7.8),
                   dict(t=3600, ph=8.1, rm_source="other", rm_ph=8.2)]
        self.assertEqual(tank_reading(history, "rm", 3600)["rm_ph"], 7.8)
        self.assertIsNone(tank_reading(history, "rm", 3700))
        self.assertIsNone(tank_reading(history, None, 3600))
        history[0]["rm_ph"] = None
        self.assertIsNone(tank_reading(history, "rm", 3600))

    def test_time(self):
        for minute in ("32", "44"):
            self.assertEqual(sample_time("2026-12-31T09:" + minute, "Europe/Berlin"),
                             sample_time("2026-12-31T08:00Z", "UTC"))

    def test_dst(self):
        for stamp in ("2026-10-25T02:32", "2026-03-29T02:32"):
            with self.assertRaises(ValueError):
                sample_time(stamp, "Europe/Berlin")

    def test_two_sources(self):
        sources = [{"kind": "ml", "factor": factor, "key": k}
                   for k, factor in zip("ab", (706, 16))]
        self.assertEqual(balance(sources, dict(a=0,b=0), dict(a=706,b=16), HOUR), (2, []))
        with self.assertRaises(ValueError):
            balance(
                sources * 2, dict(a=0,b=0), dict(a=706,b=16), HOUR)

    def test_refill(self):
        source = [dict(key="k", kind="tank", factor=16)]
        self.assertIsNone(balance(source, {"k": 3}, {"k": 250}, HOUR)[0])
        self.assertEqual(balance(source, {"k": 19}, {"k": 3}, HOUR),
                         (1, ["Kanisterbilanz geschätzt"]))

    def test_plan(self):
        self.assertEqual(balance([dict(key="k", kind="plan", daily=1.2)], {}, {}, DAY),
                         (1.2, ["Sollmenge"]))

    def test_reset(self):
        self.assertIsNone(self.tick(meters={"pump": 0})["rate"])

    def test_gap(self):
        self.t += HOUR
        row = self.tick()
        self.assertIsNone(row["rate"])
        self.assertFalse(row["learn"])

    def test_restart(self):
        self.tick(use=0)
        self.s = json.loads(json.dumps(self.s))
        self.assertFalse(evaluate(self.s, dict(t=self.t), self.cfg))
        self.assertEqual(self.s["bio"], "Grün")
        self.tick(use=0)
        self.assertEqual(self.s["bio"], "Gelb")

    def test_transient(self):
        self.tick(kh=10, ph=7.6)
        for _ in range(5):
            self.tick()
            self.assertEqual(self.s["bio"], "Grün")

    def test_bolus(self):
        self.assertAlmostEqual(self.tick(dose=2)["rate"], .05)
        self.assertEqual(self.s["bio"], "Grün")

    def test_water_change(self):
        self.s["pause"] = self.t + 3 * HOUR
        for _ in range(4):
            self.assertFalse(self.tick(use=0, ph=7.5)["learn"])
        self.assertEqual(self.s["bio"], "Grün")

    def test_air(self):
        for _ in range(8):
            self.assertFalse(self.tick(co2=1500, ph=7.75)["learn"])
        self.assertFalse(self.tick(co2=450, ph=7.85)["low_ph"])
        self.assertEqual(self.s["bio"], "Grün")
        self.assertEqual(self.s["lime"], "Unklar")

    def test_lime(self):
        for _ in range(6):
            self.tick(ph=7.9)
        self.assertEqual(self.s["lime"], "Erschöpfung möglich")
        self.assertEqual(self.s["bio"], "Grün")

    def test_alarm_and_recovery(self):
        for expected in ["Grün", "Gelb", "Rot"]:
            self.assertFalse(self.tick(use=0, ph=7.8)["learn"])
            self.assertEqual(self.s["bio"], expected)
        self.tick()
        self.assertEqual(self.s["bio"], "Rot")
        self.tick()
        self.tick()
        self.assertEqual(self.s["bio"], "Grün")

    def test_learning(self):
        self.assertFalse(self.tick(history=True)["learn"])
        self.assertIsNone(reference(self.s["hours"], "rate", "Nacht"))
        self.assertAlmostEqual(reference(self.s["hours"], "rate", "Tag")[0], .05)

    def test_missing(self):
        self.assertFalse(self.tick(kh="unavailable", ph="nan")["learn"])
        self.assertIsNone(self.tick()["rate"])

    def test_pattern(self):
        self.assertEqual(pattern([[2] + [0]*23]*3), "Bolus")
        self.assertEqual(pattern([[.1]*24]*3), "kontinuierlich")
        self.assertEqual(pattern([[.1,0]*12]*3), "verteilt")

    def test_daily(self):
        for _ in range(36):
            self.tick()
        self.assertAlmostEqual(self.s["days"][-1]["kh"], 1.2)

    def test_partial(self):
        for _ in range(3):
            self.tick(use=0, co2=None, ph=None)
        self.assertEqual(self.s["bio"], "Gelb")
        self.assertEqual(self.s["lime"], "Unklar")

    def test_recurring(self):
        for _ in range(2):
            self.tick(use=0)
            if self.s["bio"] == "Gelb":
                break
            for _ in range(23):
                self.tick()
        self.assertEqual(self.s["bio"], "Gelb")

    def test_daily_reference(self):
        for _ in range(100):
            self.tick()
        self.assertAlmostEqual(self.s["references"]["24h"][0], 1.2)

    def test_no_dose_data(self):
        self.cfg["sources"] = []
        row = self.tick()
        self.assertIsNone(row["rate"])
        self.assertTrue(row["learn_ph"])
        self.assertIn("Versorgung unbekannt", self.s["quality"])

    def test_no_plan_vote(self):
        self.cfg["sources"] = [dict(kind="plan", key="daily", daily=1.2)]
        for _ in range(10):
            self.tick(use=0)
        self.assertEqual(self.s["bio"], "Grün")
        self.assertIn("Sollmenge", self.s["quality"])

    def test_tank_uncertainty(self):
        self.cfg["sources"] = [dict(kind="tank", key="tank", factor=16)]
        for i in range(4):
            self.tick(use=0, meters={"tank": 300 - i * .8})
            if i < 3:
                self.assertEqual(self.s["bio"], "Grün")
        self.assertEqual(self.s["bio"], "Gelb")

    def test_interval_dose(self):
        src = [dict(kind="interval", key="direct")]
        self.assertEqual(balance(src, {"direct": 2}, {"direct": 2}, HOUR), (2, []))
        self.assertIsNone(balance(src, {}, {}, HOUR)[0])

    def test_slow_decline(self):
        for _ in range(48):
            self.tick()
        baseline = self.s["references"]["Tag"]["rate"][0]
        for use in (.048, .046, .044, .042, .039, .038, .037):
            self.tick(use=use)
            self.assertEqual(self.s["bio"], "Grün")
        row = self.tick(use=.036)
        self.assertEqual(self.s["bio"], "Gelb")
        self.assertFalse(row["learn_rate"])
        self.assertAlmostEqual(self.s["references"]["Tag"]["rate"][0], baseline)

    def test_trend_needs_repetition(self):
        for _ in range(48):
            self.tick()
        self.tick(use=.035)
        for _ in range(7):
            self.tick()
        self.assertEqual(self.s["bio"], "Grün")

    def test_live_archive_without_kh(self):
        from live import capture
        state = {}
        for hour in range(24 * 367):
            point = dict(t=hour * HOUR, ph=8, co2=610, extra={"po4": .03})
            self.assertTrue(capture(state, point, self.cfg))
        self.assertEqual(len(state["observations"]), 2160)
        self.assertEqual(len(state["observation_days"]), 366)
        self.assertEqual(state["observation_days"][0]["po4"]["median"], .03)
        self.assertNotIn("bio", state)

    def test_capture_restart(self):
        from live import capture
        state = {}
        capture(state, dict(t=3601, co2=500), self.cfg)
        state = json.loads(json.dumps(state))
        self.assertFalse(capture(state, dict(t=3650, co2=700), self.cfg))
        self.assertEqual(state["observations"][0]["co2"], 500)
        capture(state, dict(t=7200), {"sources": []})
        self.assertEqual([r["config"] for r in state["observations"]], [0, 1])

    def test_dashboard(self):
        from live import dashboard
        for _ in range(30):
            self.tick()
        report = dashboard(self.s["hours"])
        self.assertEqual(report["consumption"], 1.2)
        self.assertEqual(report["difference"], 0)
        self.t += HOUR
        self.tick()
        self.assertIsNone(dashboard(self.s["hours"])["consumption"])


class SwitchTests(unittest.TestCase):
    def test_ignore_crossing_interval_only(self):
        state = {}
        cfg = {"sources": [{"kind": "dkh", "key": "pump"}], "inputs_since": HOUR+100}
        for t, reading in [(1, 0), (2, 20), (3, 20.1)]:
            evaluate(state, dict(t=t*HOUR, phase="Tag", kh=8, ph=8, co2=550,
                                 meters={"pump": reading}), cfg)
        a, b, c = state["hours"]
        self.assertIn("Sensorwechsel", b["flags"])
        self.assertIsNone(b["dose"])
        self.assertIsNone(b["rate"])
        self.assertAlmostEqual(c["dose"], .1)


class AquaDeltaTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.cfg = {"sources": [{"key": "pump", "kind": "dkh"}]}
        for _ in range(97):
            self.tick(-.302)

    def tick(self, change, source="tank", phase="Tag", dose=.05):
        t = (len(self.state.get("hours", [])) + 1) * HOUR
        meter = self.state["hours"][-1]["meters"]["pump"] if "hours" in self.state else 0
        evaluate(self.state, dict(t=t, kh=8, ph=8, co2=550, meters={"pump": meter+dose},
                 aw_delta=change, aw_source=source, phase=phase), self.cfg)
        return self.state["hours"][-1]

    def test_signed_delta_independent_of_ph(self):
        self.assertFalse(self.tick(-.2)["aw_low"])
        self.assertTrue(self.tick(-.4)["aw_low"])
        self.assertFalse(self.tick(-.4)["aw_confirmed"])
        row = self.tick(-.4)
        self.assertTrue(row["aw_confirmed"])
        self.assertEqual(row["ph_delta"], 0)
        self.assertEqual(row["bio"], "Grün")
        self.assertEqual(row["aw_reference"], -.302)

    def test_separate_sources_and_phases(self):
        self.assertIsNone(self.tick(-.4, "other")["aw_reference"])
        self.assertIsNone(self.tick(-.4, phase="Nacht")["aw_reference"])
        self.assertFalse(self.tick(None)["aw_low"])

    def test_combined_warning(self):
        self.tick(-.4, dose=.035)
        self.assertEqual(self.tick(-.4, dose=.035)["bio"], "Grün")
        row = self.tick(-.4, dose=.035)
        self.assertEqual(row["bio"], "Gelb")
        self.assertIn("AquaWiz", row["reason"])

    def test_evening_low_is_normal_but_same_value_in_morning_is_not(self):
        self.state = {}
        for hour in range(1, 24 * 4 + 1):
            self.tick(-.40 if hour % 24 >= 18 else -.30)
        for _ in range(6):
            row = self.tick(-.30)
        morning = self.tick(-.40)
        self.assertEqual(morning["aw_reference"], -.30)
        self.assertTrue(morning["aw_low"])
        for _ in range(10):
            self.tick(-.30)
        evening = self.tick(-.40)
        self.assertEqual(evening["aw_reference"], -.40)
        self.assertFalse(evening["aw_low"])
        self.assertEqual(evening["aw_days"], 4)

    def test_local_hour_dst_and_warmup(self):
        from core import aqua_signal
        from datetime import datetime
        def stamp(iso):
            return int(datetime.fromisoformat(iso).timestamp())
        base = [dict(phase="Nacht", aw_source="a", learn_aw_delta=True, aw_delta=-.38,
                     t=stamp(s)) for s in ("2026-10-24T02:00:00+02:00",
                                           "2026-10-25T02:00:00+02:00",
                                           "2026-10-25T02:00:00+01:00")]
        sample = dict(t=stamp("2026-10-27T02:00:00+01:00"), phase="Nacht",
                      time_zone="Europe/Berlin", aw_source="a", aw_delta=-.49)
        cold = aqua_signal(base, sample, True)
        self.assertEqual(cold["aw_days"], 2)
        self.assertIsNone(cold["aw_reference"])
        self.assertFalse(cold["aw_low"])
        base.append(dict(base[-1], t=stamp("2026-10-26T02:00:00+01:00")))
        result = aqua_signal(base, sample, True)
        self.assertEqual(result["aw_hour"], 2)
        self.assertEqual(result["aw_days"], 3)
        self.assertTrue(result["aw_low"])


class DosingRegimeTests(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.cfg = {"sources": [{"key": "pump", "kind": "dkh"}]}
        self.t, self.kh, self.meter = 0, 10., 0.

    def tick(self, dose=0., use=.025, **kwargs):
        self.t += HOUR
        self.kh += dose - use
        self.meter += dose
        evaluate(self.state, dict(t=self.t, kh=self.kh, meters={"pump": self.meter},
            phase="Tag", ph=8.1, co2=550, **kwargs), self.cfg)
        return self.state["hours"][-1]

    def test_initial_pause_resume_no_false_alarm_and_relearn(self):
        for _ in range(30):
            self.tick()
        self.assertEqual(self.state["dosing_regime"]["mode"], "paused")
        self.assertEqual(self.state["bio"], "Grün")
        old_reference = self.state["references"]["Tag"]["rate"]
        # The same consumption, but now the KH is held constant.
        for _ in range(4):
            row = self.tick(dose=.025)
        regime = self.state["dosing_regime"]
        self.assertEqual(regime["change"], "resume")
        self.assertEqual(regime["mode"], "active")
        self.assertAlmostEqual(row["rate"], .025)
        self.assertFalse(row["learn_rate"])
        self.assertFalse(row["learn_ph"])
        self.assertEqual(self.state["bio"], "Grün")
        self.assertEqual(self.state["references"]["Tag"]["rate"], old_reference)
        self.state = json.loads(json.dumps(self.state))
        for _ in range(24):
            row = self.tick(dose=.025)
        self.assertTrue(row["learn_rate"])
        self.assertFalse(row["learning_hold"])
        self.assertEqual(self.state["dosing_regime"]["change"], "resume")

    def test_daily_bolus_and_small_schedule_shift(self):
        for i in range(100):
            # One bolus delayed by one hour.
            self.tick(dose=.6 if i in (0, 24, 49, 72, 96) else 0)
        regime = self.state["dosing_regime"]
        self.assertEqual(regime["mode"], "active")
        self.assertNotIn("change", regime)
        self.assertEqual(self.state["bio"], "Grün")

    def test_pause_resume_and_major_amount_change(self):
        for _ in range(50):
            self.tick(dose=.025)
        self.assertEqual(self.state["dosing_regime"]["mode"], "active")
        for _ in range(30):
            self.tick()
        self.assertEqual(self.state["dosing_regime"]["change"], "pause")
        for _ in range(4):
            self.tick(dose=.025)
        self.assertEqual(self.state["dosing_regime"]["change"], "resume")
        for _ in range(26):
            self.tick(dose=.025)
        for _ in range(30):
            self.tick(dose=.06, use=.06)
        self.assertEqual(self.state["dosing_regime"]["change"], "increase")

    def test_no_false_pause_after_measurement_gap(self):
        for _ in range(50):
            self.tick(dose=.025)
        self.t += 2 * HOUR
        for _ in range(10):
            self.tick()
        regime = self.state["dosing_regime"]
        self.assertFalse(regime["valid"])
        self.assertEqual(regime["mode"], "active")
        self.assertNotIn("change", regime)

    def test_no_actual_data_no_inferred_regime(self):
        self.cfg = {"sources": [{"key": "plan", "kind": "plan", "daily": .6}]}
        for _ in range(40):
            self.tick()
        self.assertNotIn("dosing_regime", self.state)

    def test_alarms_continue_during_dosing_transition(self):
        for _ in range(30):
            self.tick()
        for _ in range(4):
            self.tick(dose=.025)
        for _ in range(6):
            row = self.tick(dose=.025, use=0)
        self.assertTrue(row["learning_hold"])
        self.assertTrue(row["low_kh"])
        self.assertEqual(self.state["bio"], "Rot")

    def test_major_intervention_retains_data_and_alarms(self):
        from core import mark_major_intervention
        for _ in range(30):
            self.tick(dose=.025)
        old = self.state["references"]["Tag"]["rate"]
        self.state["night"] = {"reference": -.3, "forecast": {"need": .2}}
        start = self.t + 10
        mark_major_intervention(self.state, start)
        self.assertEqual(len(self.state["hours"]), 30)
        self.assertEqual(self.state["night"]["reference"], -.3)
        self.assertNotIn("forecast", self.state["night"])
        self.kh += .8  # abrupt water-change KH jump
        for _ in range(4):
            row = self.tick(dose=.025)
            self.assertIsNone(row["rate"])
        row = self.tick(dose=.025, use=0, aw_delta=-.3, aw_source="a")
        self.assertAlmostEqual(row["rate"], 0)
        self.assertTrue(row["learning_hold"])
        self.assertFalse(row["learn_aw_delta"])
        self.assertEqual(self.state["references"]["Tag"]["rate"], old)
        for _ in range(5):
            row = self.tick(dose=.025, use=0)
        self.assertEqual(self.state["bio"], "Rot")
        self.assertFalse(row["learn_rate"])
        self.assertTrue(row["learning_hold"])

    def test_upgrade_can_detect_resume_from_stored_data(self):
        for _ in range(60):
            self.tick()
        self.state.pop("dosing_regime")
        for _ in range(4):
            self.tick(dose=.025)
        self.assertEqual(self.state["dosing_regime"]["change"], "resume")

    def test_resume_after_midnight_counter_reset(self):
        for _ in range(60):
            self.tick()
        self.tick(dose=.025)
        self.tick(dose=.025)
        self.meter = 0  # daily cumulative counter resets
        row = self.tick(dose=.025)
        self.assertIn("Zählerreset", row["flags"])
        self.assertIsNone(self.state["dosing_regime"]["daily"])
        self.state.pop("dosing_regime")  # also works with an upgrade here
        for _ in range(3):
            self.tick(dose=.025)
        r = self.state["dosing_regime"]
        self.assertEqual(r["change"], "resume")
        self.assertIsNone(r["daily"])
        self.assertGreaterEqual(r["observed"], .05)
        self.assertEqual(r["mode"], "active")


class Offset(unittest.TestCase):
    def match(self, now=6240, source="rm", current=8.12, previous=None, hour=3600, ph=8.05):
        from core import ph_correction
        history = [dict(t=t, rm_source="rm", rm_ph=p)
                   for t, p in [(3580, 7.99), (3640, 8.0), (6240, 8.12), (7200, 8.2)]]
        return ph_correction(history, now, source, "kh", current, previous, hour, ph)

    def test_signed(self):
        from feedback import signed
        self.assertEqual(self.match()["offset"], -.06)
        self.assertEqual(signed(self.match(ph=8.19)["offset"]), "-0,2")
        self.assertEqual(signed(self.match(ph=7.79)["offset"]), "+0,2")
        pair = self.match()
        pair["offset"] = .06
        self.assertEqual(self.match(previous=pair, ph=None)["offset"], -.06)

    def test_delayed_and_out_of_order(self):
        self.assertEqual(self.match(now=8000)["offset"], -.06)
        pair = self.match(now=9900, hour=7200)
        self.assertEqual(pair["offset"], .15)
        self.assertEqual(self.match(now=9900, previous=pair), pair)

    def test_missing_and_expired(self):
        pair = self.match()
        for change in (dict(source="other", previous=pair), dict(now=10800, previous=pair),
                       dict(hour=0), dict(hour=7200), dict(ph=None), dict(ph=0)):
            self.assertEqual(self.match(**change), {})
        self.assertEqual(self.match(previous=pair, current=None), pair)


class Retention(unittest.TestCase):
    def test_existing_archive_and_config_indices(self):
        from live import prune, oldest_sample
        now = 1500 * DAY
        state = dict(configurations=list("ABCDE"),
                     hours=[dict(t=now-90*DAY, config=0), dict(t=now-89*DAY, config=3)],
                     observations=[dict(t=now-85*DAY, config=1), dict(t=now-2*DAY, config=3)],
                     night=dict(nights=list(range(35))))
        for _ in range(2):
            prune(state, now)
            state = json.loads(json.dumps(state))
            self.assertEqual(state["configurations"], list("BDE"))
            self.assertEqual([r["config"] for r in state["observations"]], [0, 1])
            self.assertEqual([r["config"] for r in state["hours"]], [1])
            self.assertEqual(state["night"]["nights"], list(range(7, 35)))
            self.assertEqual(oldest_sample(state, []), now-89*DAY)
            self.assertEqual(state["last_cleanup"], now)

    def test_calendar_retention(self):
        from live import prune
        for year, start in (("2028-02-29", "2025-02-28"), ("2027-01-02", "2024-01-02")):
            now, cutoff = [sample_time(d+"T12:00:00Z", "UTC") for d in (year, start)]
            day = cutoff // DAY
            state = {k: [{"day": day-1}, {"day": day}] for k in ("days", "observation_days")}
            state["events"] = [[cutoff-1, "lime"], [cutoff, "major"]]
            prune(state, now)
            self.assertEqual(state["events"], [[cutoff, "major"]])
            for key in ("days", "observation_days"):
                self.assertEqual(state[key], [{"day": day}])

    def test_empty_and_offline(self):
        from live import prune, oldest_sample, capture
        state = {"hours": [{"t": 0}], "events": [[0, "major"]]}
        capture(state, {"t": 1500*DAY}, {})
        self.assertEqual(state["hours"], [])
        self.assertEqual(state["events"], [])
        self.assertIsNone(oldest_sample({}, []))
        self.assertEqual(oldest_sample({}, [{"t": 42}]), 42)

    def test_file_sizes(self):
        from tempfile import TemporaryDirectory
        from live import storage_mb
        with TemporaryDirectory() as root:
            paths = [Path(root)/k for k in ("main", "buffer")]
            self.assertIsNone(storage_mb(paths))
            paths[0].write_bytes(bytes(100000))
            paths[1].write_bytes(bytes(1234))
            self.assertEqual(storage_mb(paths), .101234)

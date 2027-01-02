"""Presentation of source errors, observation gaps and reference progress."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components/riffwaechter"))
from quality import report


class Quality(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(kh="sensor.kh", co2="sensor.co2", light="light.lamp",
                        sources=[dict(name="Balling", key="pump", entity="sensor.pump", kind="ml")])
        self.options = {}
        self.states = {v: SimpleNamespace(state="8", attributes={})
                       for v in ("sensor.ph", "sensor.co2", "light.lamp", "sensor.pump")}
        self.row = dict(t=100000, phase="Tag", flags=[], meters={"pump": 4})
        self.data = {"rm_source": "sensor.ph", "hours": [self.row]}

    def show(self, *flags):
        self.row["flags"] = list(flags)
        return report(self.data, self.cfg, self.options, self.states.get, 100000, "Europe/Berlin")

    def test_start_does_not_blame_setup(self):
        self.row["phase"] = "unbekannt"
        text, details = self.show("Start", "Probenkontext fehlt", "CO₂ fehlt", "Lichtphase fehlt",
                                  "pH fehlt", "KH-Referenz fehlt", "pH-Referenz fehlt")
        self.assertTrue(text.startswith("Warten"))
        self.assertEqual(details["messluecken"], [])
        self.assertFalse(details["einrichtung_pruefen"])

    def test_real_setup_and_missing_live_value(self):
        self.cfg.pop("co2")
        self.states["sensor.ph"].state = "unavailable"
        text, d = self.show("CO₂ fehlt")
        self.assertIn("Einrichtung prüfen", text)
        self.assertIn("Raum-CO₂", text)
        self.assertIn("sensor.ph", d["messluecken"][0])
        self.assertNotIn("pH Tag", str(d["lernfortschritt"]))

    def test_wrong_unit_and_old_sample(self):
        self.states["sensor.co2"].attributes["unit_of_measurement"] = "mg/L"
        self.assertIn("ppm", self.show("CO₂ fehlt")[0])
        self.states["sensor.co2"].attributes["unit_of_measurement"] = "ppm"
        self.assertIn("Messlücke", self.show("CO₂ fehlt")[0])
        self.assertIn("Lernphase", self.show()[0])

    def test_no_dosing(self):
        self.cfg["sources"] = []
        self.assertIn("Versorgung ungeklärt", self.show()[0])
        self.options["no_dosing"] = True
        self.assertTrue(self.show()[0].startswith("Lernphase"))

    def test_meter(self):
        self.assertIn("Zweiten Wert", self.show("Dosierdaten fehlen")[0])
        self.row["meters"] = {}
        self.assertIn("Messlücke", self.show("Dosierdaten fehlen")[0])
        self.assertIn("zurückgesetzt", self.show("Zählerreset")[0])
        self.assertIn("aufgefüllt", self.show("Refill")[0])

    def test_progress(self):
        self.data["hours"] = [
            dict(t=100000-i*3600, learn_rate=True, learn_ph=True, ph_source="sensor.ph", rate=.05, ph=8,
                 phase="Tag" if i <= 3 else "Nacht") for i in range(8, 0, -1)] + [self.row]
        self.row.update(aw_hour=19, aw_days=2, aw_delta=-.302)
        text, d = self.show("KH-Referenz fehlt", "pH-Referenz fehlt")
        self.assertIn("KH Tag 3/6", text)
        self.assertIn("pH Tag 3/6", text)
        self.assertIn("19 Uhr 2/3", text)
        self.assertLessEqual(len(text), 255)
        self.assertFalse(d["einrichtung_pruefen"])

    def test_maintenance_and_timestamp(self):
        self.data.update(pause=103600)
        self.assertIn("pausiert bis", self.show()[0])
        self.data.update(kh_error=True, quality="KH-Zeitattribut fehlt: xyz")
        self.assertIn("Einrichtung prüfen", self.show()[0])
        self.data.update(quality="KH-Probe mindestens zwei Stunden alt")
        self.assertIn("Messlücke", self.show()[0])
        self.data.update(quality="Warte auf erste neue Probe")
        self.assertIn("Warten", self.show()[0])

    def test_dosing_resume_and_major_intervention(self):
        self.data["dosing_regime"] = dict(mode="active", valid=True, daily=.4,
            change="resume", changed_at=99500, until=186000)
        text, details = self.show()
        self.assertIn("Beobachtung", text)
        self.assertIn("KH-Dosierung wieder aufgenommen", text)
        self.assertEqual(details["kh_zugabe_24h_dkh"], .4)
        self.assertEqual(details["referenzlernen_pausiert_bis_unix"], 186000)
        self.data.update(major_at=99900, major_until=272700)
        text, details = self.show()
        self.assertIn("Großer Eingriff", text)
        self.assertEqual(details["referenzlernen_pausiert_bis_unix"], 272700)
        self.cfg.pop("co2")
        self.assertTrue(self.show()[0].startswith("Einrichtung prüfen"))

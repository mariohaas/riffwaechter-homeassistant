import json
import sys
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "custom_components/riffwaechter"))
from feedback import blocked, calibration, decide, propose, queue, refresh, selected, watch_offset, watch_sample
from core import learning_hold


class Feedback(unittest.TestCase):
    def trace(self, values):
        d, rows = {}, []
        for i, v in enumerate(values):
            now = i * 60
            rows.append(dict(t=now, rm_source="rm", rm_ph=v))
            calibration(d, rows, "rm", v, now)
        return d

    def test_buffers(self):
        for buffers in ([4.2, 6.9], [7.1, 3.8], [7.0]):
            d = self.trace([8.1] + list(buffers) + [8.04]*6)
            self.assertTrue(blocked(d, "rm", 60, 800))
            self.assertFalse(blocked(d, "other", 60, 800))
            e = selected(d)
            decide(d, e["id"], 0, "yes", 800)
            self.assertEqual(d["review_rm"], e["t"])
            decide(d, e["id"], 1, "no", 850)
            self.assertFalse(blocked(d, "rm", 60, 850))
            self.assertIsNone(d["review_rm"])

    def test_no_return(self):
        self.assertFalse(self.trace([8.04] + [7.1]*40).get("buffer_run"))
        self.assertFalse(self.trace([8.04, 7.95, 7.85]).get("reviews"))

    def test_offset(self):
        d = {}
        for hour, v in enumerate([-.2,-.19,-.01,.01]):
            watch_offset(d, dict(source="rm", kh="kh", hour=3600*hour, offset=v))
        self.assertEqual(len(d["reviews"]), 1)
        self.assertEqual(selected(d)["confidence"], "Hoch")
        self.assertIsNone(d["review_aw"])

    def test_defer_and_stale(self):
        d = {}
        propose(d, "major", 100, "Test")
        propose(d, "major", 100, "Test")
        propose(d, "dose", 120, "Test")
        decide(d, "major-100", 0, "later", 200)
        d = json.loads(json.dumps(d))
        self.assertEqual(len(queue(d, 210)), 1)
        refresh(d, 21800)
        self.assertEqual(len(queue(d, 21800)), 2)
        with self.assertRaises(ValueError):
            decide(d, "major-100", 0, "yes", 21800)
        decide(d, "major-100", 2, "yes", 21800)
        self.assertTrue(learning_hold(d, 22000))
        decide(d, "major-100", 3, "no", 22100)
        self.assertFalse(learning_hold(d, 22200))

    def test_alert_dedup(self):
        d = {"bio":"Rot", "hours":[{"t":123, "aw_confirmed":True}]}
        watch_sample(d)
        d["hours"].append({"t":3723, "aw_confirmed":True})
        watch_sample(d)
        self.assertEqual(len(queue(d, 4000)), 2)
        decide(d, "bio-123", 0, "no", 4000)
        self.assertEqual(d["bio"], "Rot")

    def test_device_feedback(self):
        d = {"hours":[dict(t=3600,kh=8,ph=8),dict(t=7200,kh=8.9,ph=8.3)],
             "lime":"Erschöpfung möglich","night":{"level":"Gelb"},
             "dosing_regime":{"change":"resume","changed_at":7200}}
        watch_sample(d)
        self.assertEqual({e["kind"] for e in d["reviews"]},{"major","lime","dose","night"})
        d["lime"] = "Unauffällig"
        d["hours"].append(dict(t=10800,kh=8.9,ph=8.3))
        watch_sample(d)
        decide(d,"replace-10800",0,"yes",11000)
        self.assertEqual(d["review_replace"],10800)

    def test_learning(self):
        d = {}
        for i in range(4):
            propose(d,"aw",i,"Test",before=-.2,after=0)
            if i < 3:
                decide(d,"aw-"+str(i),0,"yes",i)
        self.assertEqual(selected(d)["confidence"],"Hoch")

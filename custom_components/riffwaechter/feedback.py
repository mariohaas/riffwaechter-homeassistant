"""Local observations and reversible user annotations. Never write to hardware."""
from statistics import median

H = 3600
TITLES = {"rm": "ReefManager kalibriert", "aw": "AquaWiz-pH korrigiert",
          "dose": "KH-Dosierung verändert", "lime": "Atemkalk erschöpft",
          "replace": "Atemkalk gewechselt", "major": "Großer Eingriff",
          "bio": "Biologische Auffälligkeit", "night": "Auffällige Nachtbilanz",
          "delta": "AquaWiz ΔpH auffällig"}
ACTIONS = {"yes": "Bestätigt", "no": "Verworfen", "later": "Zurückgestellt"}


def signed(value):
    if value is None:
        return None
    return (f"{value:+.4f}".rstrip("0").rstrip(".") if value else "0,00").replace(".", ",")


def queue(d, now):
    return [e for e in d.get("reviews", []) if e["state"] == "Offen" or
            (e["state"] == ACTIONS["later"] and e["until"] <= now)]


def selected(d):
    return next((e for e in d.get("reviews", []) if e["id"] == d.get("selected")), None)


def refresh(d, now):
    events = d.setdefault("reviews", [])
    events[:] = [e for e in events if now - e["t"] < 1095*24*H][-35:]
    for e in events:
        if e["state"] == ACTIONS["later"] and now >= e["until"]:
            e.update(state="Offen", rev=e["rev"]+1)
    if not selected(d):
        d["selected"] = next((e["id"] for e in queue(d, now)), None)
    for kind in ("rm", "aw", "major", "replace"):
        d["review_"+kind] = max((e["t"] for e in events if e["kind"] == kind
                                and e["state"] == ACTIONS["yes"]), default=None)


def propose(d, kind, t, reason, confidence="Mittel", **extra):
    events = d.setdefault("reviews", [])
    key = f"{kind}-{t}"
    if any(e["id"] == key for e in events):
        return
    votes = [e["state"] for e in events if e["kind"] == kind and
             e["state"] in ("Bestätigt", "Verworfen")][-5:]
    if kind in ("rm", "aw"):
        measure = t-extra["start"] if kind == "rm" else abs(extra["before"]-extra["after"])
        known = [e["measure"] for e in events if e["kind"] == kind and
                 "measure" in e and e["state"] == "Bestätigt"][-8:]
        extra["measure"] = measure
        if len(known) >= 3 and abs(median(known)-measure) <= max(.02, .25*median(known)):
            confidence = "Hoch"
    if len(votes) >= 3 and votes.count("Verworfen") >= 3:
        confidence = "Gering"
    events.append(dict(id=key, t=t, kind=kind, title=TITLES[kind], reason=reason,
                       confidence=confidence, state="Offen", rev=0, **extra))
    if not selected(d) or selected(d)["state"] != "Offen":
        d["selected"] = key
    refresh(d, t)


def decide(d, key, revision, action, now):
    event = next((e for e in d.get("reviews", []) if e["id"] == key), None)
    if not event or event["rev"] != revision or action not in ACTIONS:
        raise ValueError("Auswahl veraltet. Bitte erneut auswählen.")
    event.update(state=ACTIONS[action], rev=revision+1, answered=now, until=now+6*H)
    event.setdefault("log", []).append([now, action])
    del event["log"][:-10]
    if event["kind"] == "dose":
        regime = d.get("dosing_regime", {})
        if regime.get("changed_at") == event["t"]:
            regime["review"] = action
            if action == "no":
                regime["settling"] = True
    if d.get("selected") == key:
        d["selected"] = None
    refresh(d, now)


def calibration(d, history, source, value, now):
    """Quarantine abrupt excursions until recovery or timeout."""
    run = d.get("buffer_run")
    if run and (run["source"] != source or now-run["start"] > 2100):
        d.pop("buffer_run", None)
        run = None
    if not source or value is None:
        if run:
            run.pop("back", None)
        return
    if run and now-run.get("seen", now) > 100:
        run.pop("back", None)
    if run:
        run["seen"] = now
    band = 4 if abs(value-4) <= .5 else 7 if abs(value-7) <= .5 else None
    if not run and band:
        prior = [r["rm_ph"] for r in history[-5:] if r.get("rm_source") == source
                 and 0 < now-r["t"] <= 240 and r.get("rm_ph") is not None
                 and 7.5 < r["rm_ph"] < 9]
        if prior and median(prior)-value >= .45:
            run = d["buffer_run"] = dict(start=now, source=source, base=median(prior), bands={})
    if not run:
        return
    if band:
        run["bands"][str(band)] = value
    if abs(value-run["base"]) > .35 or value <= 7.5:
        run.pop("back", None)
        if now-run["start"] >= 1800:
            d.pop("buffer_run")
        return
    if now-run.setdefault("back", now) < 300:
        return
    d.pop("buffer_run")
    values = " → ".join(f"{v:.2f}" for v in run["bands"].values())
    propose(d, "rm", now, f'pH {run["base"]:.2f} → {values} → {value:.2f}. '
            'Nach Rückkehr fünf Minuten stabil. Betroffene Proben ausgesetzt.',
            "Hoch" if len(run["bands"]) == 2 else "Mittel",
            start=run["start"], source=source)


def blocked(d, source, hour, now):
    if hour is None:
        return False
    run = d.get("buffer_run")
    if run and run["source"] == source and run["start"]-60 <= hour <= now+60:
        return True
    return any(e["kind"] == "rm" and e["source"] == source and e["state"] != "Verworfen"
               and e["start"]-60 <= hour <= e["t"]+60 for e in d.get("reviews", []))


def watch_offset(d, pair):
    if not pair:
        return
    old = d.get("last_pair")
    if old and (old["source"], old["kh"]) == (pair["source"], pair["kh"]):
        gap = pair["hour"]-old["hour"]
        if gap <= 0:
            return
        a, b = old["offset"], pair["offset"]
        if gap <= 2*H and abs(a-b) >= .08 and (abs(b) <= .04 or abs(a-b) >= .15):
            propose(d, "aw", pair["hour"], f'Offset {signed(a)} → {signed(b)}. '
                    'Korrektur, Kalibrierung oder Reset möglich.', before=a, after=b)
        if gap == H:
            for e in d.get("reviews", [])[-10:]:
                if (e["kind"] == "aw" and e["t"] == old["hour"] and abs(b-a) <= .03
                        and e["confidence"] == "Mittel"):
                    e["confidence"] = "Hoch"
                    e["reason"] += " Folgemessung stabil."
    d["last_pair"] = dict(pair)


def watch_sample(d):
    row = d["hours"][-1]
    t = row["t"]
    regime = d.get("dosing_regime", {})
    if regime.get("changed_at") == t:
        change = {"resume": "wieder gestartet", "pause": "pausiert",
                  "increase": "erhöht", "decrease": "verringert"}.get(regime["change"], "verändert")
        propose(d, "dose", t, f"KH-Zugabe {change}. Dosierverlauf prüfen.", "Hoch")
    flags = d.setdefault("review_flags", {})
    prev = d["hours"][-2] if len(d["hours"]) > 1 else {}
    checks = {
        "lime": (d.get("lime") == "Erschöpfung möglich", "Wiederholt niedriger pH bei stabiler KH-Bilanz."),
        "replace": (flags.get("lime") and d.get("lime") == "Unauffällig",
                    "pH nach Erschöpfungshinweis wieder unauffällig. Wurde der Atemkalk gewechselt?"),
        "bio": (d.get("bio") in ("Gelb", "Rot"), d.get("reason", "KH-Verlauf prüfen")),
        "night": (bool(d.get("night", {}).get("level")), d.get("night", {}).get("reason") or "Nachtbilanz prüfen."),
        "delta": (row.get("aw_confirmed"), "ΔpH wiederholt unter der Stundenreferenz."),
        "major": (prev and prev.get("ph_source") == row.get("ph_source") and t-prev["t"] <= 4500 and all(r.get("kh") and r.get("ph") for r in (prev,row))
                  and abs(row["kh"]-prev["kh"]) >= .6 and abs(row["ph"]-prev["ph"]) >= .2,
                  "KH und pH sprangen gleichzeitig um mindestens 0,6 dKH und 0,2 pH. Eingriff prüfen.")}
    for kind, (active, reason) in checks.items():
        if active and not flags.get(kind):
            propose(d, kind, t, reason)
        flags[kind] = bool(active)

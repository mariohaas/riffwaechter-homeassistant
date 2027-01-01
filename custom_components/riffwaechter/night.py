"""One decision per complete dark period. Positive changes mean rising KH."""
from statistics import median

HOUR = 3600
EPS = .05
MIN_NIGHTS = 3


def period(rows):
    """Measure from the first sample in one phase to the first in the next."""
    if len(rows) < 5 or any(r["kh"] is None or r["maintenance"] or
                           "Probenkontext fehlt" in r["flags"] for r in rows):
        return None
    if any("Sensorwechsel" in r["flags"] for r in rows[1:]):
        return None
    if any(not 2700 <= b["t"] - a["t"] <= 4500 for a, b in zip(rows, rows[1:])):
        return None
    start, end = rows[0], rows[-1]
    result = dict(start=start["t"], end=end["t"], evening=start["kh"], morning=end["kh"],
                  change=round(end["kh"] - start["kh"], 4), dose=None, net=None,
                  confirmed=False, estimated=False,
                  learning_hold=any(r.get("learning_hold") for r in rows))
    if any(r["dose"] is None or "Sollmenge" in r["flags"] for r in rows[1:]):
        return result
    dose = 0
    values = [start["kh"]]
    for r in rows[1:]:
        dose += r["dose"]
        values.append(r["kh"] - dose)
    net = round(values[-1] - values[0], 4)
    inner = round(values[-2] - values[1], 4)
    result.update(dose=round(dose, 4), net=net,
                  estimated=any("Kanisterbilanz geschätzt" in r["flags"] for r in rows[1:]),
                  confirmed=abs(net) >= EPS and inner * (1 if net > 0 else -1) >= EPS / 2)
    return result


def warn(model, item, kind):
    """Do not count the same night twice. Require fresh consecutive evidence."""
    previous = model.get("last_warning", {})
    count = 1
    if previous.get("kind") == kind and 16*HOUR <= item["end"] - previous["end"] <= 32*HOUR:
        count += previous["count"]
    model["last_warning"] = dict(kind=kind, end=item["end"], count=count)
    model["level"] = "Rot" if count >= 2 else "Gelb"
    model["reason"] = kind
    model["recovery"] = 0
    item["warning"] = kind


def recover(model):
    model["recovery"] = model.get("recovery", 0) + 1
    if model["recovery"] >= 2:
        model.pop("level", None)
        model.pop("reason", None)
        model.pop("last_warning", None)


def dawn(model, item):
    nights = model.setdefault("nights", [])
    nights.append(item)
    del nights[:-28]
    model["compensation"] = "Nicht erforderlich"
    model["forecast"] = {}
    if item["net"] is None:
        model["compensation"] = "Bilanz unvollständig"
        model["recovery"] = 0
        return
    if item["confirmed"] and item["net"] < 0:
        recent = nights[-MIN_NIGHTS:]
        if (len(recent) == MIN_NIGHTS and all(n["confirmed"] and n["net"] < 0 and not n.get("learning_hold")
                         for n in recent)
                and all(16*HOUR <= b["end"]-a["end"] <= 32*HOUR for a,b in zip(recent,recent[1:]))):
            model.setdefault("consuming_since", recent[0]["start"])
        recover(model)
    elif item["net"] >= EPS:
        model["compensation"] = "Ausstehend"
        if item["confirmed"] and "consuming_since" in model:
            warn(model, item, "KH-Anstieg nach etabliertem Nachtverbrauch")
        else:
            model["recovery"] = 0
    else:
        model["recovery"] = 0


def dusk(model, day):
    nights = model.get("nights", [])
    if not nights or model.get("compensation") != "Ausstehend":
        return
    item = nights[-1]
    if not day or day["start"] != item["end"] or day["net"] is None:
        model["compensation"] = "Unbekannt"
        return
    if day.get("learning_hold"):
        item["learning_hold"] = True
    residual = round(item["net"] + day["net"], 4)
    item["residual"] = residual
    if residual < EPS:
        model["compensation"] = "Ausgeglichen"
        if "consuming_since" not in model and item["confirmed"]:
            item["balanced"] = True
            recover(model)
    else:
        model["compensation"] = "Nicht ausgeglichen"
        if item["confirmed"] and "warning" not in item:
            warn(model, item, "Nächtlicher KH-Anstieg nicht ausgeglichen")


def profile(model, now):
    recent = [n for n in model.get("nights", []) if now - n["end"] <= 28*24*HOUR]
    locked = "consuming_since" in model
    usable = [n for n in recent if n["start"] >= model.get("consuming_since", -1)
              and n["net"] is not None and "warning" not in n and not n.get("learning_hold")
              and (n["net"] < EPS or n.get("balanced"))]
    model["count"] = len(usable)
    observed = [n["change"] for n in recent if not n.get("learning_hold")]
    model["observed"] = round(median(observed), 3) if len(observed) >= MIN_NIGHTS else None
    model["reference"] = None
    model["pattern"] = "Verbrauch" if locked else "Lernphase"
    if len(usable) >= MIN_NIGHTS:
        value = round(median(n["net"] for n in usable), 3)
        model["reference"] = value
        if not locked:
            model["pattern"] = ("Ausgeglichener Anstieg" if value >= EPS else
                                "Verbrauch noch unbestätigt" if value <= -EPS else "Stabil")


def update_night(state, target=None):
    rows = state["hours"]
    row = rows[-1]
    model = state.setdefault("night", {})
    if model.get("last", -1) >= row["t"]:
        return
    model["last"] = row["t"]
    if row["phase"] == "unbekannt" or row["maintenance"] or row.get("learning_hold"):
        model["forecast"] = {}
    if len(rows) < 2 or rows[-2]["phase"] == row["phase"]:
        return
    old, new = rows[-2]["phase"], row["phase"]
    if {old, new} != {"Tag", "Nacht"}:
        return
    i = len(rows)-2
    while i > 0 and rows[i-1]["phase"] == old:
        i -= 1
    # A partial first night after setup must never train the baseline.
    complete = (i > 0 and rows[i-1]["phase"] == new and
                2700 <= rows[i]["t"]-rows[i-1]["t"] <= 4500)
    item = period(rows[i:]) if complete else None
    model["forecast"] = {}
    if new == "Tag":
        model["complete"] = item is not None
        if item:
            dawn(model, item)
        else:
            model["compensation"] = "Unbekannt"
            model["recovery"] = 0
    else:
        dusk(model, item)
    profile(model, row["t"])
    ref = model["reference"]
    if (new == "Nacht" and ref is not None and not model.get("level")
            and row["kh"] is not None and not row["maintenance"] and not row.get("learning_hold")
            and 2700 <= row["t"]-rows[-2]["t"] <= 4500
            and model.get("complete") and model["nights"][-1]["net"] is not None):
        morning = round(row["kh"] + ref, 3)
        model["forecast"] = dict(start=row["t"], morning=morning, target=target,
                                 need=round(max(0, target-morning), 3)
                                 if target is not None and 0 < target < 30 else None)

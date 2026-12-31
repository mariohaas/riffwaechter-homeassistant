"""Local observations independent of KH availability and warning rules."""
from statistics import median

HOUR = 3600
DAY = 24 * HOUR


def capture(data, context, config):
    """Keep one unmodified input snapshot per UTC hour, even without KH."""
    archive = data.setdefault("observations", [])
    t = context["t"]
    slot = t // HOUR
    if archive and archive[-1]["t"] // HOUR >= slot:
        return False
    data.setdefault("started", t)
    versions = data.setdefault("configurations", [])
    if not versions or versions[-1]["values"] != config:
        versions.append({"from": t, "values": dict(config)})
    if archive and archive[-1]["t"] // DAY != t // DAY:
        day = archive[-1]["t"] // DAY
        group = [r for r in archive[-24:] if r["t"] // DAY == day]
        daily = {"day": day, "count": len(group)}
        for key in ("ph", "co2", "no3", "po4", "salinity", "calcium"):
            values = [r.get("extra", {}).get(key, r.get(key)) for r in group]
            values = [v for v in values if v is not None]
            if values:
                daily[key] = {"min": min(values), "median": median(values),
                              "max": max(values), "count": len(values)}
        data.setdefault("observation_days", []).append(daily)
    archive.append({**context, "config": len(versions) - 1})
    for series in (archive, data.get("hours", [])):
        while series and series[0]["t"] // HOUR <= slot - 365 * 24:
            series.pop(0)
    return True


def dashboard(rows):
    """Report a full balance only across 24 complete consecutive hours."""
    window = rows[-24:]
    valid = [r for r in window if r["rate"] is not None and not r["maintenance"]]
    result = {"coverage": len(valid), "consumption": None, "expected": None,
              "difference": None, "ph_delta": rows[-1].get("ph_delta")}
    if len(valid) != 24 or len(rows) < 25 or rows[-1]["t"] - rows[-25]["t"] != DAY:
        return result
    actual = sum(r["rate"] * (r["t"] - prev["t"]) / HOUR
                 for prev, r in zip(rows[-25:-1], window))
    result["consumption"] = round(actual, 3)
    if all(r.get("expected") is not None for r in window):
        expected = sum(r["expected"] * (r["t"] - prev["t"]) / HOUR
                       for prev, r in zip(rows[-25:-1], window))
        if expected > 0:
            result.update(expected=round(expected, 3),
                          difference=round(100 * (actual / expected - 1), 1))
    return result

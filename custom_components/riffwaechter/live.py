"""Local observations independent of KH availability and warning rules."""
from datetime import datetime, timezone
from os.path import getsize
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
    prune(data, t)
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


def prune(data, now):
    """Run on startup and each UTC hour, including periods without KH."""
    cutoff = now // HOUR - 90 * 24
    for key in ("observations", "hours"):
        rows = data.get(key, [])
        while rows and rows[0]["t"] // HOUR <= cutoff:
            rows.pop(0)
    nights = data.get("night", {}).get("nights", [])
    del nights[:-28]

    utc = datetime.fromtimestamp(now, timezone.utc)
    try:
        anniversary = utc.replace(year=utc.year - 3)
    except ValueError:  # February 29
        anniversary = utc.replace(year=utc.year - 3, day=28)
    start = int(anniversary.timestamp())
    for key in ("days", "observation_days"):
        rows = data.get(key, [])
        while rows and rows[0]["day"] < start // DAY:
            rows.pop(0)
    if "events" in data:
        data["events"] = [e for e in data["events"] if e[0] >= start]

    # Both archives use positional indices. Keep the active version last.
    versions = data.get("configurations", [])
    if len(versions) > 1:
        used = {len(versions) - 1}
        for key in ("observations", "hours"):
            used.update(r.get("config") for r in data.get(key, []))
        mapping = {old: new for new, old in enumerate(
            i for i in range(len(versions)) if i in used)}
        if len(mapping) < len(versions):
            for key in ("observations", "hours"):
                for row in data.get(key, []):
                    if row.get("config") in mapping:
                        row["config"] = mapping[row["config"]]
            data["configurations"] = [versions[i] for i in mapping]
    data["last_cleanup"] = now


def oldest_sample(data, history):
    return min((rows[0]["t"] for rows in
                (history, data.get("hours"), data.get("observations")) if rows),
               default=None)


def storage_mb(paths):
    """Measure both persisted files off the event loop."""
    try:
        return round(sum(getsize(path) for path in paths) / 1_000_000, 6)
    except OSError:
        return None

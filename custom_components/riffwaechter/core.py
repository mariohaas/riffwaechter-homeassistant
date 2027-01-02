"""Pure calculations. Times in UTC epoch seconds, doses in tank-specific dKH."""
from datetime import datetime
from math import isfinite
from statistics import median
from zoneinfo import ZoneInfo

HOUR = 3600
DAY = 24 * HOUR


def number(value):
    try:
        x = float(value)
        return x if isfinite(x) else None
    except (ValueError, TypeError):
        return None


def sample_time(stamp, zone, hourly=True):
    """Reject ambiguous/nonexistent local wall times without a UTC offset."""
    dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        tz = ZoneInfo(zone)
        candidates = {dt.replace(tzinfo=tz, fold=f).timestamp() for f in (0, 1)}
        if len(candidates) != 1:
            raise ValueError("Uneindeutige oder fehlende Ortszeit")
        dt = dt.replace(tzinfo=tz)
    if hourly:
        dt = dt.replace(minute=0, second=0, microsecond=0)
    return int(dt.timestamp())


def balance(sources, before, after, seconds):
    """Each physical source contributes once. Never infer a dose across a reset."""
    if seconds <= 0:
        raise ValueError("Ungültiges Zeitintervall")
    total, flags, seen = 0.0, [], set()
    if not sources:
        return None, ["Versorgung unbekannt"]
    for src in sources:
        key, kind = src["key"], src["kind"]
        if key in seen:
            raise ValueError("Doppelte Versorgung")
        seen.add(key)
        factor = src.get("factor", 1)
        if not isfinite(factor) or factor <= 0:
            raise ValueError("Ungültiger Umrechnungsfaktor")
        if kind == "plan":
            if not isfinite(src["daily"]) or src["daily"] < 0:
                raise ValueError("Ungültige Sollmenge")
            total += src["daily"] * seconds / DAY
            flags.append("Sollmenge")
            continue
        a, b = number(before.get(key)), number(after.get(key))
        if kind == "interval":
            if b is None or b < 0:
                return None, ["Intervallmenge fehlt"]
            total += b
            continue
        if a is None or b is None or min(a, b) < 0:
            return None, ["Dosierdaten fehlen"]
        if kind not in ("ml", "dkh", "tank"):
            raise ValueError("Unbekannte Quelle")
        delta = a - b if kind == "tank" else b - a
        if delta < 0:
            return None, ["Refill" if kind == "tank" else "Zählerreset"]
        if kind == "tank":
            flags.append("Kanisterbilanz geschätzt")
        total += delta if kind == "dkh" else delta / factor
    return total, flags


# Regime detection is based on actual additions over a rolling day, not the
# instantaneous output of an individual pump (which may dose only once a day).
DOSE_ZERO = .02  # dKH / 24 h; small rounding or tank-level noise
DOSE_ACTIVE = .05
DOSE_CHANGE = .15
DOSE_CONFIRM = 3
DOSE_HOLD = DAY
MAJOR_HOLD = 48 * HOUR


def mark_major_intervention(state, now):
    """Preserve historical references; exclude the disturbed measurements."""
    state.update(major_at=now, major_until=now + MAJOR_HOLD)
    state["pause"] = max(state.get("pause", 0), now + 3 * HOUR)
    state.get("night", {}).pop("forecast", None)


def learning_hold(state, t):
    """The observation/alert path continues; only reference training pauses."""
    regime = state.get("dosing_regime", {})
    intervention = state.get("review_major")
    return ((intervention is not None and intervention <= t < intervention + MAJOR_HOLD)
            or state.get("major_at", 0) <= t < state.get("major_until", 0)
            or regime.get("changed_at", 0) <= t < regime.get("until", 0))


def dose_window(rows, epoch=-1):
    """Complete day or a lower bound from actually measured intervals."""
    rows = rows[-35:]  # 24 h at the shortest permitted 45-minute interval
    if len(rows) < 2:
        return None, 0., 0, False
    cutoff = rows[-1]["t"] - DAY
    total, coverage, last_valid = 0., 0, False
    for i, (a, b) in enumerate(zip(reversed(rows[:-1]), reversed(rows[1:]))):
        span = b["t"] - a["t"]
        dose = number(b.get("dose"))
        valid = (2700 <= span <= 4500 and dose is not None and dose >= 0
                 and not b.get("maintenance") and not a.get("maintenance")
                 and b.get("dose_observable", True) and a["t"] >= epoch
                 and not any(flag in b.get("flags", ()) for flag in
                             ("Sollmenge", "Probenkontext fehlt", "Sensorwechsel")))
        if i == 0:
            last_valid = valid
        if valid:
            # For non-hour-aligned samples, estimate the partial boundary interval.
            seconds = min(span, b["t"] - cutoff)
            total += dose * seconds / span
            coverage += seconds
        if a["t"] <= cutoff:
            break
    total = round(total, 6)
    return total if coverage == DAY else None, total, coverage, last_valid


def daily_dose(rows, epoch=-1):
    return dose_window(rows, epoch)[0]


def update_dosing_regime(state, rows, cfg):
    """Track a real or estimated dosing regime without changing alarm votes."""
    t = rows[-1]["t"]
    sources = cfg.get("sources", [])
    epoch = cfg.get("inputs_since", -1)
    if not sources or any(s["kind"] == "plan" for s in sources) or all(
            s["key"] == "no_dosing" for s in sources):
        state.pop("dosing_regime", None)
        return
    regime = state.setdefault("dosing_regime", {})
    if regime.get("epoch", -1) != epoch:
        regime.clear()
    regime["epoch"] = epoch
    total, observed, coverage, last_valid = dose_window(rows, epoch)
    positive = last_valid and observed >= DOSE_ACTIVE
    regime.update(valid=total is not None, daily=total, observed=observed,
                  coverage=coverage, positive=positive, last=t)
    if "mode" not in regime:
        # On upgrade, recover the last complete day from the preceding 48 h.
        # This also handles a midnight counter reset shortly after resumption.
        recent = rows[-100:]
        earlier = [r for r in recent if r["t"] <= t - DAY]
        old = daily_dose(earlier, epoch) if earlier and t - DAY - earlier[-1]["t"] <= 4500 else None
        if old is None and total is None:
            # When the prior day's window is missing, find a recent stable
            # classification, not just the last complete window which may
            # already contain the first new dose.
            for i in range(len(recent)-1, 2, -1):
                if t - recent[i-1]["t"] > 2 * DAY:
                    break
                values = [daily_dose(recent[:i-j], epoch) for j in range(3)]
                if any(v is None for v in values):
                    continue
                if all(v <= DOSE_ZERO for v in values) or all(v >= DOSE_ACTIVE for v in values):
                    old = values[0]
                    break
        initial = total if old is None else old
        if initial is None:
            return
        if initial <= DOSE_ZERO:
            regime.update(mode="paused", reference=initial)
        elif initial >= DOSE_ACTIVE:
            regime.update(mode="active", reference=initial)
        else:
            return
        if old is None:
            return
    mode, ref = regime["mode"], regime["reference"]
    change = None
    if mode == "paused":
        # A known zero-dose regime plus positive observed additions is evidence
        # of resumption even when a daily pump counter has reset. Missing
        # intervals themselves never contribute a zero or positive dose.
        if positive:
            change = "resume"
    elif total is not None:
        if total <= DOSE_ZERO:
            change = "pause"
        elif t >= regime.get("until", 0) and abs(total - ref) >= max(DOSE_CHANGE, .5 * ref):
            change = "increase" if total > ref else "decrease"
    # Settle the amount baseline at the end of a confirmed transition. A
    # subsequent true pause or restart is still detected during the hold.
    if regime.get("settling") and total is not None and t >= regime.get("until", 0):
        regime.update(reference=total, settling=False)
        if change in ("increase", "decrease"):
            change = None
    if change is None:
        regime.pop("candidate", None)
        regime.pop("votes", None)
        return
    votes = regime.get("votes", 0) + 1 if regime.get("candidate") == change else 1
    regime.update(candidate=change, votes=votes)
    if votes < DOSE_CONFIRM:
        return
    regime.pop("review", None)
    regime.update(mode="paused" if change == "pause" else "active",
                  reference=total if total is not None else ref, change=change, changed_at=t,
                  until=t + DOSE_HOLD, settling=True)
    regime.pop("candidate", None)
    regime.pop("votes", None)


def pattern(days):
    """Heuristic on complete days of hourly additions."""
    if len(days) < 3 or any(len(d) != 24 or None in d for d in days):
        return "unbekannt"
    totals = list(map(sum, days))
    if min(totals) <= 0:
        return "unbekannt"
    if median(max(d) / sum(d) for d in days) >= .65:
        return "Bolus"
    active = median(sum(v > 0 for v in d) for d in days)
    if max(totals) - min(totals) > .3 * median(totals):
        return "möglicherweise verbrauchsabhängig"
    return "kontinuierlich" if active >= 20 else "verteilt"


def reference(rows, key, phase=None, minimum=6):
    values = [r[key] for r in rows if r.get("learn_" + key, r.get("learn")) and r.get(key) is not None
              and (phase is None or r["phase"] == phase)]
    if len(values) < minimum:
        return None
    center = median(values)
    return center, median(abs(x - center) for x in values)


def aqua_signal(base, sample, valid):
    """Signed pH minus pH(O). Only compare measurements of the same instrument."""
    source = sample.get("aw_source")
    delta = number(sample.get("aw_delta"))
    phase = sample.get("phase")
    comparable = bool(source and valid and delta is not None and phase in ("Tag", "Nacht")
                      and not sample.get("history"))
    history = [r for r in base if source and r.get("aw_source") == source
               and r["phase"] == phase]
    # Match the local sampling hour, not the time the result arrived.
    # Repeated DST hours contribute only one daily median.
    tz = ZoneInfo(sample.get("time_zone", "UTC"))
    now = datetime.fromtimestamp(sample["t"], tz)
    daily = {}
    for r in history:
        if not r.get("learn_aw_delta") or r.get("aw_delta") is None:
            continue
        dt = datetime.fromtimestamp(r["t"], tz)
        if dt.hour == now.hour and dt.date() < now.date():
            daily.setdefault(dt.date(), []).append(r["aw_delta"])
    values = [median(v) for v in daily.values()]
    center = median(values) if len(values) >= 3 else None
    limit = None
    if center is not None:
        spread = median(abs(v - center) for v in values)
        limit = round(center - max(.03, 3 * spread), 5)
    low = bool(comparable and limit is not None and delta < limit)
    window = base[-3:]
    confirmed = bool(low and sum(
        r.get("aw_source") == source and r["phase"] == phase and r.get("aw_hour") is not None and r.get("aw_low", False)
        and sample["t"] - r["t"] <= 4 * HOUR for r in window
    ) >= 2)
    return dict(aw_delta=delta, aw_source=source, aw_ph=sample.get("aw_ph"),
                aw_ph_o=sample.get("aw_ph_o"), aw_reference=center,
                aw_hour=now.hour, aw_days=len(values), aw_limit=limit,
                aw_low=low, aw_confirmed=confirmed, learn_aw_delta=comparable and not low)


def evaluate(state, sample, cfg):
    """Mutate JSON state once per distinct sample. No wall-clock polling votes."""
    t = sample["t"]
    rows = state.setdefault("hours", [])
    previous = rows[-1] if rows else None
    if previous and t <= previous["t"]:
        return False
    span = t - previous["t"] if previous else 0
    maintenance = t <= state.get("pause", -1)
    gap = not 2700 <= span <= 4500
    flags = list(sample.get("flags", []))
    if gap:
        flags.append("Datenlücke" if previous else "Start")
    if maintenance:
        flags.append("Wartung")
    phase = sample.get("phase", "unbekannt")
    kh, ph, co2 = (number(sample.get(k)) for k in ("kh", "ph", "co2"))
    if kh is None or not 0 < kh < 30:
        kh = None
        flags.append("KH fehlt")
    if ph is None or not 5 < ph < 11:
        ph = None
        flags.append("pH fehlt")
    if co2 is None or not 250 <= co2 <= 10000:
        co2 = None
        flags.append("CO₂ fehlt")
    if phase == "unbekannt":
        flags.append("Lichtphase fehlt")
    dose = rate = None
    switched = previous is not None and previous["t"] <= cfg.get("inputs_since", -1)
    if switched:
        flags.append("Sensorwechsel")
    if not switched and not gap and not maintenance and not previous["maintenance"]:
        dose, issues = balance(cfg.get("sources", []), previous["meters"],
                               sample.get("meters", {}), span)
        flags.extend(issues)
        if dose is not None and kh is not None and previous["kh"] is not None:
            rate = (previous["kh"] + dose - kh) * HOUR / span
    base = [r for r in rows[-900:] if t - r["t"] <= 28 * DAY]
    kr = reference(base, "rate", phase)
    source = sample.get("ph_source")
    ph_base = [r for r in base if r.get("ph_source") == source]
    pr = reference(ph_base, "ph", phase)
    limit = cfg.get("co2_ref", 800)
    # Empirical correction only if paired observations span enough CO2.
    pairs = [(r["co2"], r["ph"]) for r in ph_base if r.get("learn_ph", r["learn"])
             and r["phase"] == phase and r["co2"] is not None and r["ph"] is not None]
    slope = None
    if len(pairs) >= 12:
        mid = median(x for x, _ in pairs)
        low = [(x, y) for x, y in pairs if x <= mid]
        high = [(x, y) for x, y in pairs if x > mid]
        if min(len(low), len(high)) >= 4:
            dx = median(x for x, _ in high) - median(x for x, _ in low)
            if dx >= 100:
                slope = min(0, max(-.001, (median(y for _, y in high)
                                             - median(y for _, y in low)) / dx))
    ventilation = co2 is not None and (co2 > limit or (
        previous and previous["co2"] is not None and abs(previous["co2"] - co2) >= 150))
    expected = pr[0] if pr else None
    if expected is not None and co2 is not None and slope is not None:
        expected += slope * (co2 - mid)
    valid = not switched and not gap and not maintenance and not sample.get("flags")
    estimated = "Sollmenge" in flags or "Kanisterbilanz geschätzt" in flags
    reliable = valid and rate is not None and "Sollmenge" not in flags
    if estimated:
        flags.append("KH eingeschränkt")
    if co2 is not None and co2 >= cfg.get("co2_high", 1200):
        flags.append("Raum-CO₂ hoch")
    low_kh = bool(reliable and kr and kr[0] > 0 and
                  kr[0] - rate > max(cfg.get("kh_drop", .4) * kr[0], 3 * kr[1], .025 if estimated else .01))
    low_ph = bool(valid and pr and ph is not None and co2 is not None
                  and not ventilation and expected - ph > max(cfg.get("ph_drop", .12), 3 * pr[1]))
    # Compare against an older baseline so slow changes do not immediately
    # become normal. A complete window needs several separate weak intervals.
    old = reference([r for r in base if t - r["t"] >= DAY], "rate", phase, 12)
    weak = bool(reliable and old and old[0] > 0 and
                old[0] - rate > max(old[0] * cfg.get("kh_drop", .4) / 2,
                                    2 * old[1], .015 if estimated else .005))
    row = dict(t=t, ph_source=source, weak=weak, expected=kr[0] if kr else None,
               reported=sample.get("reported"), received=sample.get("received"),
               config=sample.get("config"), light=sample.get("light"),
               schedule=sample.get("schedule"),
               ph_delta=round(ph - expected, 3) if ph is not None and expected is not None else None, phase=phase, kh=kh, ph=ph, co2=co2, rate=rate, dose=dose,
               meters=sample.get("meters", {}), maintenance=maintenance, flags=flags,
               low_kh=low_kh, low_ph=low_ph, ventilation=bool(ventilation),
               learn=False, extra=sample.get("extra", {}))
    row["dose_observable"] = not sample.get("history") and not sample.get("flags")
    rows.append(row)
    update_dosing_regime(state, rows, cfg)
    hold = learning_hold(state, t)
    row["learning_hold"] = hold
    row.update(aqua_signal(base, sample, valid))
    if hold:
        row["learn_aw_delta"] = False
    recent = [r for r in rows[-12:] if t - r["t"] < 12 * HOUR]
    trend = bool(weak and len(recent) >= 6 and
                 all(r.get("rate") is not None and not r["maintenance"] for r in recent[-6:])
                 and sum(r.get("weak", False) for r in recent[-6:]) >= (5 if estimated else 4))
    votes = sum(r["low_kh"] for r in recent)
    recurring = sum(r["low_kh"] and 20 * HOUR <= t - r["t"] < 72 * HOUR
                    and r["phase"] == phase for r in base)
    delta_alert = (row["aw_confirmed"] and (low_kh or weak) and any(
        r.get("aw_source") == row["aw_source"] and r["phase"] == phase
        and (r["low_kh"] or r.get("weak")) for r in recent[-4:-1]))
    row["ok"] = reliable and not (low_kh or low_ph or weak or row["aw_confirmed"])
    combined = sum(r["low_kh"] and r["low_ph"] for r in recent if r.get("ph_source") == source)
    status = state.get("bio", "Lernphase")
    if reliable and kr:
        if low_kh and (combined >= 3 or votes >= 6):
            status = "Rot"
        elif low_kh and (votes >= (3 if estimated else 2) or recurring >= (2 if estimated else 1)) and status != "Rot":
            status = "Gelb"
        elif (trend or delta_alert) and status != "Rot":
            status = "Gelb"
        elif len(recent) >= 3 and all(r["ok"]
                                       for r in recent[-3:]):
            status = "Grün"
    state["bio"] = status
    if maintenance:
        reason = "Wartung"
    elif not reliable:
        reason = "KH-Bilanz eingeschränkt"
    elif kr is None:
        reason = "KH-Referenz wird aufgebaut"
    elif delta_alert and status != "Rot":
        reason = "AquaWiz-ΔpH und KH-Verbrauch rückläufig"
    elif low_kh:
        reason = "KH-Verbrauch unter Referenz"
    elif trend or weak:
        reason = "KH-Verbrauch rückläufig" if trend else "Rückgang noch unbestätigt"
    elif row["aw_confirmed"] and status not in ("Gelb", "Rot"):
        reason = "AquaWiz-ΔpH wiederholt unter Referenz"
    elif ventilation:
        reason = "Raum-CO₂ beeinflusst die pH-Bewertung"
    elif low_ph:
        reason = "pH unter Referenz"
    elif status in ("Gelb", "Rot"):
        reason = "Erholung noch unbestätigt"
    else:
        reason = "Keine bestätigte Abweichung"
    state["reason"] = reason
    row.update(reason=reason, bio=status)
    clean = valid and not (hold or weak or low_kh or low_ph or sample.get("history")
                           or status in ("Gelb", "Rot") or previous["maintenance"])
    row["learn_rate"] = clean and reliable and not (
        kr and abs(rate - kr[0]) > max(.1, 5 * kr[1]))
    row["learn_ph"] = clean and ph is not None and co2 is not None and not ventilation
    row["learn"] = row["learn_rate"] and row["learn_ph"]
    state["references"] = {
        label: {k: reference(ph_base if k == "ph" else base, k, part) for k in ("rate", "ph")}
        for label, part in (("Tag", "Tag"), ("Nacht", "Nacht"), ("Gesamt", None))}
    state["references"]["24h"] = reference(state.get("days", [])[-28:], "kh", minimum=3)
    lime = [r for r in recent if r.get("ph_source") == source and r["t"] > max(state.get("lime_reset", -1), state.get("review_replace") or -1)]
    state["lime"] = "Unklar"
    if reliable and pr and kr and ph is not None and co2 is not None and not ventilation and not low_kh and status == "Grün":
        state["lime"] = "Unauffällig"
        if len(lime) >= 6 and all(r["low_ph"] and not r["low_kh"] and r["rate"] is not None
                                  for r in lime[-6:]):
            state["lime"] = "Erschöpfung möglich"
    row["lime"] = state["lime"]
    if kr is None:
        flags.append("KH-Referenz fehlt")
    if pr is None:
        flags.append("pH-Referenz fehlt")
    state["quality"] = ", ".join(dict.fromkeys(flags)) or "Gut"
    if previous and previous["t"] // DAY != t // DAY:
        day = previous["t"] // DAY
        group = [r for r in rows[-26:] if r["t"] // DAY == day]
        rates = [r["rate"] for r in group if r["rate"] is not None]
        stats = {}
        for key in ("kh", "ph", "co2"):
            values = [r[key] for r in group if r[key] is not None]
            if values:
                stats[key] = [min(values), median(values), max(values)]
        state.setdefault("days", []).append(dict(day=day, count=len(rates), stats=stats,
            kh=sum(rates) if len(rates) == 24 else None,
            doses=[r["dose"] for r in group], learn=len(group) == 24 and all(r["learn_rate"] for r in group)))
        state["pattern"] = pattern([d["doses"] for d in state["days"][-7:]])
    while rows and rows[0]["t"] <= t - 90 * DAY:
        rows.pop(0)
    return True


def ph_correction(history, now, source, instrument, current, previous, hour, original):
    """Match only the same tank and the sampling hour, independent of result arrival."""
    pair = dict(previous or {})
    if pair:
        pair["offset"] = round(pair["reefmanager"] - pair["aquawiz"], 4)
    if (not source or pair.get("source") != source or pair.get("kh") != instrument
            or not 0 <= now - pair.get("hour", -7200) < 7200):
        pair = {}
    if (source and hour is not None and 0 <= now - hour < 7200
            and hour > pair.get("hour", -1) and original is not None and 5 < original < 11):
        row = tank_reading(history, source, hour)
        if row:
            pair = dict(source=source, kh=instrument, hour=hour, captured=row["t"],
                        reefmanager=row["rm_ph"], aquawiz=original,
                        offset=round(row["rm_ph"] - original, 4))
    return pair


def tank_reading(history, source, when):
    """Use only the selected instrument within one minute of the sample."""
    if not source:
        return None
    return min((r for r in history if r.get("rm_source") == source
                and abs(r["t"] - when) <= 60 and r.get("rm_ph") is not None
                and 5 < r["rm_ph"] < 11),
               key=lambda r: abs(r["t"] - when), default=None)

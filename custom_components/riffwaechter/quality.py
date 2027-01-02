"""User-facing diagnosis. Never use presentation strings as alarm inputs."""
from datetime import datetime
from zoneinfo import ZoneInfo


def report(data, cfg, options, lookup, now, zone):
    """Separate live configuration checks from the last sampled values."""
    check, gaps, waiting, learning, notes = [], [], [], [], []
    rows = data.get("hours", [])
    last = rows[-1] if rows else {}
    flags = set(last.get("flags", ()))
    phase = last.get("phase", "unbekannt")
    sources = cfg.get("sources", [])
    dosing = bool(sources or options.get("no_dosing"))
    raw = data.get("quality", "")
    paused = data.get("pause", 0) > now

    def inspect(label, entity):
        state = lookup(entity)
        if state is None:
            check.append(f"{label} – {entity} nicht gefunden. Zuordnung im Zahnrad prüfen.")
            return False
        if state.state in ("unknown", "unavailable", ""):
            gaps.append(f"{label} – {entity} liefert gerade keinen Wert.")
            return False
        return True

    if data.get("kh_error") or raw == "KH oder Zeitstempel fehlt bzw. veraltet":
        if raw.startswith("Warte auf"):
            waiting.append("Nächste KH-Probe nach der Änderung abwarten.")
        elif raw == "KH-Entität fehlt":
            check.append(f"KH – {cfg['kh']} nicht gefunden. Zuordnung im Zahnrad prüfen.")
        elif "Zeitattribut" in raw or "ungültig" in raw or "Zukunft" in raw:
            check.append(f"{raw}. Zeitattribut und Uhrzeit der KH-Quelle prüfen.")
        else:
            gaps.append(f"{raw}. Letzte Messung von {cfg['kh']} prüfen.")
        flags.clear()
    elif raw.startswith(("Sensorwechsel", "Warte auf")) or not rows:
        waiting.append("Erste neue KH-Probe abwarten.")
        flags.clear()

    ph_ready = True
    for key, label in (("ph", "ReefManager-pH"), ("co2", "Raum-CO₂")):
        entity = data.get("rm_source") if key == "ph" else cfg.get(key)
        if not entity:
            ph_ready = False
            check.append(f"{label} nicht zugeordnet. Für die pH-Referenz im Zahnrad auswählen.")
        elif not inspect(label, entity):
            ph_ready = False
        else:
            unit = lookup(entity).attributes.get("unit_of_measurement")
            if key == "co2" and unit and unit.lower() != "ppm":
                ph_ready = False
                check.append(f"Raum-CO₂ – {entity} liefert {unit}. Raumluftsensor in ppm wählen.")
            elif "Probenkontext fehlt" not in flags:
                if key == "co2" and "CO₂ fehlt" in flags:
                    gaps.append("Raum-CO₂ zur Probenzeit fehlte oder lag außerhalb von 250–10.000 ppm.")
                if key == "ph" and "pH fehlt" in flags:
                    gaps.append("Kein passender pH-Wert zur KH-Probe. Messzeit und Wert prüfen.")
    light = [cfg[k] for k in ("light", "schedule") if cfg.get(k)]
    if not light:
        check.append("Lichtphase nicht zugeordnet. Lichtleistung oder Zeitplan auswählen.")
    else:
        for entity in light:
            inspect("Lichtphase", entity)
        if "Lichtphase fehlt" in flags and "Probenkontext fehlt" not in flags:
            waiting.append("Lichtphase noch unklar. Stabiles Lichtsignal oder Zeitplan abwarten.")
    if not dosing:
        check.append("KH-Versorgung ungeklärt. Dosierweg eintragen oder keine Zugaben bestätigen.")
    for src in sources:
        if src.get("entity"):
            inspect(src.get("name") or "Dosierung", src["entity"])
    if "KH fehlt" in flags:
        gaps.append("KH außerhalb des gültigen Bereichs. Messwert prüfen.")
    if "Probenkontext fehlt" in flags:
        if "Start" in flags:
            waiting.append("Erste Probe ohne Begleitwerte. Nächste volle Stunde und KH-Messung abwarten.")
        else:
            gaps.append("Zur Probenzeit fehlen Begleitwerte. Nächste vollständige Probe abwarten.")
    elif "Start" in flags or "Sensorwechsel" in flags:
        waiting.append("Für die erste KH-Bilanz ist eine zweite Probe nötig.")
    if "Datenlücke" in flags:
        gaps.append("Probenabstand außerhalb von 45–75 Minuten. Dieses Intervall entfällt.")
    if "Dosierdaten fehlen" in flags and "Probenkontext fehlt" not in flags:
        previous = rows[-2] if len(rows) > 1 else {}
        for src in sources:
            if src.get("kind") not in ("ml", "dkh", "tank"):
                continue
            key = src["key"]
            name = src.get("name") or key
            current = last.get("meters", {}).get(key)
            before = previous.get("meters", {}).get(key)
            if current is None or current < 0:
                gaps.append(f"{name} – kein gültiger Dosierwert zur Probenzeit.")
            elif before is None or before < 0:
                waiting.append(f"{name} – erster Zählerstand vorhanden. Zweiten Wert abwarten.")
    if "Intervallmenge fehlt" in flags:
        gaps.append("Dosiermenge fehlt für diese Probe. Zeitstempel der Intervallquelle prüfen.")
    if "Zählerreset" in flags:
        waiting.append("Dosierzähler zurückgesetzt. Bilanz ab dem nächsten vollständigen Intervall.")
    if "Refill" in flags:
        waiting.append("Kanister aufgefüllt. Bilanz ab dem nächsten vollständigen Intervall.")
    if paused:
        end = datetime.fromtimestamp(data["pause"], ZoneInfo(zone)).strftime("%d.%m. %H:%M")
        label = "Großer Eingriff" if data.get("major_at", 0) <= now < data.get("major_until", 0) else "Wartung"
        waiting.insert(0, f"{label} – Bilanz pausiert bis {end} Uhr.")
    elif "Wartung" in flags or raw == "Wartung":
        waiting.append("Wartung beendet. Nächste neue Probe abwarten.")
    major_until = data.get("major_until", 0)
    if data.get("review_major") is not None:
        major_until = max(major_until, data["review_major"] + 48*3600)
    major_active = data.get("major_at", 0) <= now < major_until
    regime = data.get("dosing_regime", {})
    dose_hold = regime.get("changed_at", 0) <= now < regime.get("until", 0)
    changes = {"pause": "KH-Dosierpause erkannt",
               "resume": "KH-Dosierung wieder aufgenommen",
               "increase": "KH-Dosierung deutlich erhöht",
               "decrease": "KH-Dosierung deutlich reduziert"}
    if major_active:
        end = datetime.fromtimestamp(major_until, ZoneInfo(zone)).strftime("%d.%m. %H:%M")
        notes.append(f"Großer Eingriff – Referenzlernen bis {end} pausiert.")
    if dose_hold and regime.get("change") in changes:
        message = changes[regime["change"]]
        if data.get("kh_error") or not (regime.get("valid") or regime.get("positive")):
            message = "Zuletzt: " + message
        end = datetime.fromtimestamp(regime["until"], ZoneInfo(zone)).strftime("%d.%m. %H:%M")
        notes.append(f"{message} – Referenzlernen bis {end} pausiert.")
    elif regime.get("valid") and regime.get("mode") == "paused" and not data.get("kh_error"):
        notes.append("Keine relevante KH-Zugabe in den letzten 24 Stunden.")
    plan = any(s.get("kind") == "plan" for s in sources)
    if plan:
        notes.append("Nur Sollmenge für mindestens einen Dosierweg. KH-Referenz und KH-Alarm pausieren.")
    if any(s.get("kind") == "tank" for s in sources):
        notes.append("KH-Zugabe aus dem Kanisterfüllstand geschätzt.")
    if "Raum-CO₂ hoch" in flags or last.get("ventilation"):
        notes.append("Raum-CO₂ beeinflusst die pH-Auswertung. Diese Probe zählt nicht zur pH-Referenz.")
    if not data.get("kh_error") and last.get("aw_source") and last.get("aw_delta") is None:
        gaps.append("AquaWiz ΔpH – kein Wertepaar mit identischer Messzeit.")
    if not data.get("kh_error") and last.get("aw_confirmed"):
        notes.append("AquaWiz ΔpH wiederholt unter der Stundenreferenz.")

    if phase in ("Tag", "Nacht") and not data.get("kh_error"):
        base = [r for r in rows[-900:] if r.get("phase") == phase
                and last["t"] - r["t"] <= 28 * 86400]
        for key, name, enabled in (("rate", "KH", dosing and not plan),
                                   ("ph", "pH", ph_ready)):
            if not enabled:
                continue
            n = sum(1 for r in base if r.get("learn_" + key, r.get("learn"))
                    and r.get(key) is not None and (key != "ph" or r.get("ph_source") == data.get("rm_source")))
            if n < 6:
                learning.append(f"{name} {phase} {n}/6")
            elif name + "-Referenz fehlt" in flags:
                waiting.append(f"{name}-Referenz {phase} ab der nächsten passenden Probe verfügbar.")
        if last.get("aw_delta") is not None and last.get("aw_days", 0) < 3:
            hour = last.get("aw_hour")
            if hour is not None:
                learning.append(f"ΔpH {hour:02d} Uhr {last.get('aw_days', 0)}/3 Vergleichstage")
    night = data.get("night", {})
    if dosing and not plan and light and night.get("count", 0) < 3:
        learning.append(f"Nachtprofil {night.get('count', 0)}/3 Nächte")
    coverage = data.get("dashboard", {}).get("coverage")
    if dosing and not plan and coverage is not None and coverage < 24:
        learning.append(f"KH-Bilanz {coverage}/24 Stunden")

    groups = [("Einrichtung prüfen", check), ("Messlücke", gaps), ("Warten", waiting),
              ("Lernphase", learning), ("Beobachtung", notes)]
    if major_active or dose_hold or plan or last.get("ventilation") or last.get("aw_confirmed"):
        groups[-2:] = [groups[-1], groups[-2]]
    status, messages = next(((name, items) for name, items in groups if items), ("Gut", []))
    text = status
    if messages:
        if status == "Lernphase":
            text += " · " + " · ".join(messages)
        else:
            visible = []
            for item in messages:
                if visible and len(" · ".join(visible + [item])) > 185:
                    break
                visible.append(item)
            text += " · " + " · ".join(visible)
            if len(messages) > len(visible):
                text += f" (+{len(messages)-len(visible)})"
    return text if len(text) <= 255 else text[:254] + "…", {
        "status": status, "einrichtung_pruefen": check, "messluecken": gaps,
        "warten": waiting, "lernfortschritt": learning, "beobachtung": notes,
        "probenzeit_unix": last.get("t"), "lichtphase": phase,
        "dosierstatus": ("Keine relevante Zugabe" if regime.get("mode") == "paused"
                         else "Dosierung aktiv" if regime.get("mode") == "active"
                         else "Unbekannt") if regime.get("valid") and not data.get("kh_error") else
                        "Dosierung beobachtet (Tagesbilanz unvollständig)"
                        if regime.get("positive") and not data.get("kh_error") else "Unbekannt",
        "kh_zugabe_24h_dkh": regime.get("daily") if not data.get("kh_error") else None,
        "kh_zugabe_erfasst_dkh": regime.get("observed") if not data.get("kh_error") else None,
        "dosierbilanz_stunden": round(regime.get("coverage", 0) / 3600, 2),
        "dosieraenderung": changes.get(regime.get("change")),
        "dosieraenderung_unix": regime.get("changed_at"),
        "referenzlernen_pausiert_bis_unix": max(
            major_until if major_active else 0,
            regime.get("until", 0) if dose_hold else 0) or None,
        "letzter_grosser_eingriff_unix": data.get("major_at"),
    }

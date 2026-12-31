# Riffwächter

Rein lesende Frühwarnung für Meerwasseraquarien. Entwicklungsstand, noch keine Freigabe für den Betrieb. Keine Gerätesteuerung oder Push-Nachrichten.

## Abnahme

1. Zeitlich eindeutige Proben, quellengetrennte KH-Bilanz und robuste Referenzen. Kein biologischer Stufenwechsel durch eine einzelne Probe. Wiederkehrende Abweichungen innerhalb von 72 Stunden erkennen, sofern Daten und Referenzen ausreichen.
2. HA-Einrichtung, persistenter Zustand und getrennte Anzeigen für Biologie, Datenqualität und Atemkalk. Neustart und Datenlücken dürfen keine neuen Proben erzeugen.
3. Installation prüfen und historische Problemphasen im Beobachtungsmodus auswerten. Problemdaten vom Lernen ausschließen. Benachrichtigungen erst nach Validierung.

Tests lokal mit `python3 -m unittest discover -s tests -v`. CI läuft auf den selbst gehosteten Riffwächter-Runnern mit den Labels `fruehwarnsystem` und `trusted` bei Push auf `main` oder manuell auf `main`. Der Rechenkern verwendet System-Python, der HA-Test eine isolierte Python-3.14-Umgebung über uv.

## Einrichtung im Testsystem

Den Ordner `custom_components/riffwaechter` vollständig in `config/custom_components/` übernehmen, Home Assistant neu starten und unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach Riffwächter suchen. Die HACS-Datei ist vorhanden. Die Installation aus einem privaten Repository wurde noch nicht erprobt.

- Als KH-Quelle dient z. B. `sensor.aquaristik_aquawiz_kh`. Für AquaWiz wird das Ergebnis über `last_measurement_utc` auf die volle Stunde der Probenentnahme zurückgeführt. Der Ersatz über `-` ist nur bei zeitnah aktualisierten Sensoren sinnvoll.
- Für Originalwasser `sensor.aquaristik_aquawiz_ph` wählen. Der Stundenhöchstwert des Raum-CO₂ ist kein Momentanwert. Für die Korrektur den aktuellen CO₂-Sensor verwenden.
- Aktive Lichtphase über an/aus oder positive Leistung. Kurzzeitige Änderungen unter 15 Minuten fallen auf den binären Zeitplan zurück.
- Je physischer Versorgung genau eine Quelle. Für AquaWiz z. B. `sensor.aquaristik_aquawiz_dkh_dosed_today` als kumulativen dKH-Zähler. Nicht zusätzlich die ml-Darstellung derselben Pumpe wählen. Für eine direkte Intervallmenge muss die Entität die Zugabe zwischen voriger und aktueller Probe ausweisen und den aktuellen Zeitstempel tragen.
- 706 ml Kalkwasser bzw. 16 ml Balling KH erhöhen die KH im Beispielbecken mit 80 l um jeweils 1 dKH. Der Faktor gilt für das gesamte Becken und muss bei Volumenänderungen angepasst werden. Die Volumenangabe skaliert ihn nicht erneut.
- Kanisterstände sind Schätzungen. Ein Anstieg oder Zählerrückgang unterbricht die Bilanz. Eine manuelle Tagesmenge wird anteilig bilanziert und darf keinen KH-Alarm auslösen. Ohne erfasste Versorgung bleibt der Verbrauch unbekannt.
- Die Wartungstasten protokollieren einen Zeitpunkt und pausieren das Lernen für drei Stunden. Sie schalten keine Geräte. Die erste vollständige Bilanz erfordert zwei verwertbare Proben mit zeitlich passendem Kontext.

## Grenzen des Prototyps

Der Rechenkern erwartet Stundenproben mit 45 bis 75 Minuten Abstand. Referenzen verwenden Median und mediane absolute Abweichung der letzten 28 Tage. Die Startwerte (mindestens sechs passende Intervalle, 40 % Verbrauchsrückgang und 0,12 pH-Abweichung) sind unvalidierte Heuristiken. Rot oder Gelb braucht mehrere auffällige Verbrauchsintervalle. Die Ampel kann bei fehlenden Werten ihren alten Zustand behalten. Deshalb immer die Datenqualität mitlesen. Eine mögliche Atemkalkerschöpfung ist eine Hypothese ohne Restlaufzeit. Dosiermuster sind Schätzungen aus Stundenwerten.

`python3 scripts/replay.py datei.csv` prüft einen täglichen AquaWiz-Export auf Zeitfolge und Ausschluss vom Lernen. Der Test weist keine Alarmempfindlichkeit nach. Für eine zeitliche Validierung werden synchronisierte Stundenproben, Versorgung, Licht, Raum-CO₂ und Wartungszeitpunkte benötigt.

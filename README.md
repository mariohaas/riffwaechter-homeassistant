# Riffwächter

Rein lesende Frühwarnung für Meerwasseraquarien. Entwicklungsstand, noch keine Freigabe für den Betrieb. Keine Gerätesteuerung oder Push-Nachrichten.

## Abnahme

1. Zeitlich eindeutige Proben, quellengetrennte KH-Bilanz und robuste Referenzen. Kein biologischer Stufenwechsel durch eine einzelne Probe. Wiederkehrende Abweichungen innerhalb von 72 Stunden erkennen, sofern Daten und Referenzen ausreichen.
2. HA-Einrichtung, persistenter Zustand und getrennte Anzeigen für Biologie, Datenqualität und Atemkalk. Neustart und Datenlücken dürfen keine neuen Proben erzeugen.
3. Ab der Einrichtung im Beobachtungsmodus lernen. Es ist kein Import erforderlich. Benachrichtigungen erst nach Live-Validierung.

Tests lokal mit `python3 -m unittest discover -s tests -v`. CI läuft auf den selbst gehosteten Riffwächter-Runnern mit den Labels `fruehwarnsystem` und `trusted` bei Push auf `main` oder manuell auf `main`. Der Rechenkern verwendet System-Python, der HA-Test eine isolierte Python-3.14-Umgebung über uv.

## Einrichtung im Testsystem

Den Ordner `custom_components/riffwaechter` vollständig in `config/custom_components/` übernehmen, Home Assistant neu starten und unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** nach Riffwächter suchen. Die HACS-Datei ist vorhanden. Die Installation aus einem privaten Repository wurde noch nicht erprobt.

- Als KH-Quelle dient z. B. `sensor.aquaristik_aquawiz_kh`. Für AquaWiz wird das Ergebnis über `last_measurement_utc` auf die volle Stunde der Probenentnahme zurückgeführt. Der Ersatz über `-` ist nur bei zeitnah aktualisierten Sensoren sinnvoll.
- Den ReefManager als Becken-pH-Quelle verwenden. Der Stundenhöchstwert des Raum-CO₂ ist kein Momentanwert. Für die Korrektur den aktuellen CO₂-Sensor verwenden.
- Aktive Lichtphase über an/aus oder positive Leistung. Kurzzeitige Änderungen unter 15 Minuten fallen auf den binären Zeitplan zurück.
- Je physischer Versorgung genau eine Quelle. Für AquaWiz z. B. `sensor.aquaristik_aquawiz_dkh_dosed_today` als kumulativen dKH-Zähler. Nicht zusätzlich die ml-Darstellung derselben Pumpe wählen. Für eine direkte Intervallmenge muss die Entität die Zugabe zwischen voriger und aktueller Probe ausweisen und den aktuellen Zeitstempel tragen.
- 706 ml Kalkwasser bzw. 16 ml Balling KH erhöhen die KH im Beispielbecken mit 80 l um jeweils 1 dKH. Der Faktor gilt für das gesamte Becken und muss bei Volumenänderungen angepasst werden. Die Volumenangabe skaliert ihn nicht erneut.
- Kanisterstände sind Schätzungen. Ein Anstieg oder Zählerrückgang unterbricht die Bilanz. Eine manuelle Tagesmenge wird anteilig bilanziert und darf keinen KH-Alarm auslösen. Ohne erfasste Versorgung bleibt der Verbrauch unbekannt.
- Die normalen Wartungstasten protokollieren einen Zeitpunkt und pausieren die Bilanz und das Lernen für drei Stunden. Sie schalten keine Geräte. Die erste vollständige Bilanz danach benötigt zwei zeitlich passende Proben.

## Grenzen des Prototyps

Der Rechenkern erwartet Stundenproben mit 45 bis 75 Minuten Abstand. Referenzen verwenden Median und mediane absolute Abweichung der letzten 28 Tage. Die Startwerte (mindestens sechs passende Intervalle, 40 % Verbrauchsrückgang und 0,12 pH-Abweichung) sind unvalidierte Heuristiken. Rot oder Gelb braucht mehrere auffällige Verbrauchsintervalle. Die Ampel kann bei fehlenden Werten ihren alten Zustand behalten. Deshalb immer die Datenqualität mitlesen. Eine mögliche Atemkalkerschöpfung ist eine Hypothese ohne Restlaufzeit. Dosiermuster sind Schätzungen aus Stundenwerten.

## Live-Beobachtung ab 0.1.0-alpha.1

Ab dem ersten Start speichert die Integration pro UTC-Stunde den ersten verfügbaren Kontext separat von den KH-Proben. Bei Ausfall der KH-Quelle läuft diese Aufzeichnung weiter. Fehlende Stunden werden nicht aufgefüllt. Der Kontext enthält die zugeordneten Messwerte, Zählerstände, Licht und Zeitplan. Messwerte und Konfiguration bleiben lokal im HA-Speicher. Bei Updates denselben Konfigurationseintrag behalten und vorab ein vollständiges HA-Backup erstellen. Eine Neueinrichtung erzeugt eine neue Speicherkennung.

- **Gespeicherte Stunden** zählt die lokalen Beobachtungen der letzten 90 Tage. Das Attribut `kh_proben` zählt separat die erfassten KH-Proben. Die Tagesstatistiken bleiben drei Jahre erhalten.
- **Bilanzierte Stunden** zeigt die Zahl auswertbarer Intervalle unter den letzten 24 Proben. Der 24-h-Verbrauch bleibt bei Lücken und Zählerresets unbekannt. Ein täglich zurückgesetzter Zähler kann diese Anzeige dauerhaft einschränken.
- **Erwarteter KH-Verbrauch** summiert die jeweiligen Referenzen derselben 24 Stunden. Die Abweichung wird nur bei positiver, vollständiger Referenz angezeigt.
- **Bewertungshinweis** erläutert die letzte Einschätzung. Ein allmählicher Rückgang kann Gelb auslösen, wenn vier der letzten sechs Intervalle (bei Schätzungen fünf) unter einer mindestens einen Tag alten Referenz liegen. Dafür werden mindestens zwölf passende ältere Intervalle benötigt. Diese Schwellen müssen sich im Betrieb erst bewähren.
- **pH-Abweichung** vergleicht den Probenwert mit dem erwarteten pH der Lichtphase. Bei unzureichenden Vergleichsdaten entfällt die CO₂-Korrektur.

Der Betrieb ist rein beobachtend. Ein grüner Zustand ist keine Garantie für ein gesundes Becken. Bei Neustarts oder Wartung können zunächst Referenzen und Bilanzen fehlen.

## Nachtbilanz ab 0.1.0-alpha.2

Der Riffwächter vergleicht die erste Nachtprobe mit der ersten Tagprobe und bilanziert anschließend bis zur nächsten Nachtprobe. Dabei zählt die Lichtphase im Probenkontext. Die Messpunkte liegen im Stundenraster. Die Bilanz erfordert einen erfassten Phasenwechsel am Anfang, mindestens vier Intervalle, vollständige KH-Werte und keine Wartung. Teilnächte und Lücken werden verworfen.

- Die gemessene Änderung ist Morgen-KH minus Abend-KH. Die bereinigte Änderung zieht die erfassten Zugaben ab. Negativer Verbrauch entspricht einem bereinigten Anstieg. Die Rohwerte bleiben auch bei fehlender Dosierbilanz sichtbar. Kanisterwerte sind Schätzungen.
- Bei unbekannten Zugaben, Sollmengen oder Zählerreset bleibt die bereinigte Bilanz offen. Wenn es wirklich keine KH-Zugaben gibt und keine Quellen konfiguriert sind, lässt sich das unter **Konfigurieren** bestätigen. Bei späterer Zugabe die Bestätigung vorher entfernen.
- Ein anfänglicher Anstieg wird erst nach Ausgleich am Folgetag als normal gelernt. Ab 0,05 dKH verbleibendem Anstieg erfolgt eine Warnung. Drei aufeinanderfolgende bestätigte Verbrauchsnächte verankern den Verbrauch bis zum bewussten Beckenreset. Danach löst ein bestätigter Anstieg bereits morgens Gelb aus, auch bei späterem Tagesausgleich. Eine zweite aufeinanderfolgende Nacht mit demselben Befund führt zu Rot. Zwei bestätigte Erholungsnächte heben die Nachtwarnung auf. Die stärkere von stündlicher und nächtlicher Warnung bestimmt die angezeigte Ampel.
- Vorläufige Schwellen für diese Alpha sind 0,05 dKH für den gesamten Zeitraum und 0,025 dKH in gleicher Richtung zwischen zweiter und vorletzter Probe. Diese unabhängige Bestätigung schützt vor einzelnen Ausreißern. Die Schwellen sind noch nicht am Becken validiert.
- Das Nachtmuster zeigt die letzte Bilanz und die Zahl der Referenznächte als Attribute. Ab drei geeigneten Nächten verwendet die Prognose den Median aus höchstens 28 Nächten der letzten 28 Tage. Nach dem Wechsel zum Verbrauch zählen nur Nächte seit diesem Wechsel. Beim ersten Nachtmesswert gilt Morgen-KH = Abend-KH + typische bereinigte Änderung. Der rechnerische Bedarf ist die positive Differenz zwischen Ziel und Morgen-KH, mindestens null. Es ist eine Prognose für die ganze Nacht ab Probenzeit, keine Restdosis. Bereits geplante oder spätere Zugaben sind darin nicht abgezogen. Es erfolgt keine Steuerung. Bei Warnung wird die Prognose ausgeblendet.
- Unter **Konfigurieren** lässt sich ein Ziel-KH-Sensor zuordnen. Für einen Sensor mit der Endung `_aquawiz_kh` wird sonst automatisch der gleichnamige Sensor mit der Endung `_aquawiz_target_kh` verwendet.

**Großer Eingriff** (z. B. großer Wasserwechsel, Riffumbau, umfangreiche Reinigung): Protokolliert den Eingriff, pausiert die KH-Bilanz wie normale Wartung für drei Stunden und friert das Referenzlernen (KH, pH, AquaWiz ΔpH und Nachtprofil) für 48 Stunden ein. Bisherige Daten und Referenzen bleiben erhalten; nach der kurzen Wartung laufen Warnungen gegen diese Referenzen weiter. Während der Lernpause werden keine neuen Nachtbedarfsprognosen erstellt. Anschließend gelten die normalen Lern- und Warnregeln wieder, keine automatische Entwarnung oder Neulernung eines dauerhaft veränderten Beckens.

**Dosierregime:** Vollständige, rollierende 24-Stunden-Bilanzen tatsächlicher KH-Zugaben erkennen keine relevante Zugabe (≤ 0,02 dKH), Wiederaufnahme (≥ 0,05 dKH) und deutliche Mengenänderungen (mindestens 0,15 dKH und 50 % gegenüber der bisherigen Tagesmenge). Drei aufeinanderfolgende Auswertungen bestätigen eine Änderung; für Pause und Mengenänderungen müssen die Tagesbilanzen vollständig sein. Bei zuvor bestätigter Null-Dosierung genügen zur Wiederaufnahme positive erfasste Zugaben auch mit unvollständiger Tagesbilanz (z. B. AquaWiz-Zählerreset um Mitternacht). Anschließend pausiert das Referenzlernen 24 Stunden. Ein normaler täglicher Bolus allein zählt nicht als Änderung. Messlücken, Zählerreset und Auffüllen sind keine Null-Dosierungen. Sollmengen allein oder ausdrücklich keine konfigurierten Dosierwege erlauben keine automatische Erkennung. Kanisterbilanzen sind Schätzungen. Der Erkennungsstatus, die Tagesmenge, letzte Änderung und Lernpause stehen in den Attributen der Datenqualität. Die Schwellen und Zeitfenster sind zunächst heuristisch; bei unregelmäßigen Dosierplänen oder sehr kleinen Zugaben kann die Erkennung verzögert oder ungenau sein. Die Verbrauchsbilanz und Warnungen werden bei einer Dosieränderung nicht abgeschaltet.

**Alles verlernen / Becken neu starten** muss zweimal innerhalb von 30 Sekunden gedrückt werden. Dabei gehen alle internen Beobachtungen, Referenzen, Phasenpuffer, Wartungsereignisse und Bewertungen dieses Eintrags verloren. Die Einrichtung und der HA-Recorder bleiben erhalten. Die erste neue KH-Probe muss nach dem Reset entnommen worden sein. Ein gewöhnlicher HA-Neustart erhält den Lernstand.

## Einstellungen ändern ab 0.1.0-alpha.3

Unter **Einstellungen → Geräte & Dienste → Riffwächter → Zahnrad** erscheinen die bisherigen Sensorzuordnungen, das Zeitattribut, die Probenzeit, das Volumen, die Schwellenwerte und die Ziel-KH. Optionale Sensoren können geleert werden. Unter **KH-Versorgung oder speichern** einen Dosierweg auswählen oder neu hinzufügen. Nach der Bearbeitung erscheint wieder das Hauptformular. Erst **Einstellungen speichern** übernimmt alle Änderungen und lädt den Eintrag neu. Abbrechen verwirft den Entwurf.

Der Lernstand bleibt erhalten. Bei einem Wechsel von Messquellen, Dosierbilanz, Beckenvolumen oder Probenzeit wartet die Integration auf die nächste neue Probe und überspringt das übergreifende Bilanzintervall. Für ein tatsächlich neues Becken gibt es den separaten Reset.

## AquaWiz ΔpH und Tagesprofil ab 0.1.0-alpha.7

Der Sensor **Riffwächter AquaWiz ΔpH** zeigt pH minus pH(O) mit Vorzeichen. Von −0,302 auf −0,400 sinkt der Wert. Die bisherige **pH-Abweichung** vergleicht weiterhin den ReefManager-pH mit seinem Erwartungswert.

Die konfigurierte KH-Entität muss direkt von AquaWiz kommen. Die Zuordnung läuft über den Integrationseintrag und die Gerätekennung. Der Riffwächter nutzt die beiden Rohwerte des AquaWiz-ΔpH-Sensors oder die einzelnen AquaWiz-Sensoren mit exakt demselben Messzeitstempel wie die KH. Fehlt ein passendes Paar, bleibt ΔpH unbekannt. Die übrigen Auswertungen laufen weiter.

Der Orientierungswert −0,30 ist kein Alarmgrenzwert. Der Riffwächter lernt für jede lokale Probenstunde und Lichtphase getrennt. Der Median aus mindestens drei früheren Vergleichstagen innerhalb der letzten 28 Tage ist die Referenz. Die doppelte Herbststunde zählt als ein Tag. Für Stunden ohne ausreichende Historie wird nur der Messwert angezeigt. Beispiel: Ein um 19 Uhr üblicher Wert von −0,40 ist abends unauffällig, kann aber morgens bei einer typischen Differenz von −0,30 auffallen.

Die Sensorattribute enthalten die lokale Probenstunde, Vergleichstage, Untergrenze und Abweichung vom Stundenmedian. Ein Rückgang muss größer als 0,03 pH und größer als die dreifache mediane absolute Abweichung sein. Drei auffällige Werte unter den letzten vier Proben einschließlich der aktuellen innerhalb von vier Stunden bestätigen den Hinweis. Für eine zusätzliche gelbe Warnung muss außerdem der KH-Verbrauch aktuell und bei mindestens einer weiteren der vier Proben auffällig sein. ΔpH allein löst keine Eskalation aus. Diese Schwellen sind vorläufige Heuristiken. Die Attribute zeigen Rohwerte, Referenz, Phase, Probenzeit und Bestätigung.

## Datenqualität ab 0.1.0-alpha.10

Die Entität **Datenqualität** zeigt zuerst den wichtigsten Hinweis. In den Attributen stehen alle zutreffenden Meldungen je Kategorie. Die biologische Ampel bewertet das Becken separat.

| Status | Bedeutung und nächster Schritt |
| --- | --- |
| Einrichtung prüfen | Zuordnung, Einheit, Zeitattribut oder Dosierweg im Zahnrad prüfen. Beim Start können Entitäten kurz fehlen. |
| Messlücke | Eine Quelle ist nicht verfügbar oder lieferte zur Probenzeit keinen passenden Wert. Falls das wiederholt auftritt, die genannte Quelle prüfen. |
| Warten | Der nächste Messpunkt, ein zweiter Zählerstand oder das Ende der Wartung steht aus. |
| Lernphase | Die Referenzen werden aufgebaut. Für KH und pH zählen geeignete Intervalle der jeweils aktuellen Lichtphase. Für AquaWiz ΔpH zählen frühere Vergleichstage derselben Stunde. |
| Beobachtung | Besonderheiten wie erhöhter Raum-CO₂-Wert, geschätzte Dosierung oder auffälliges ΔpH beachten. |
| Gut | Derzeit keine offenen Datenhinweise. |

Die Attribute `einrichtung_pruefen`, `messluecken`, `warten`, `lernfortschritt` und `beobachtung` trennen die Ursachen. Der Fortschritt zeigt vorhandene verwertbare Daten, keine garantierte Restzeit. Die Zuordnungen werden minütlich geprüft. Die Auswertung der letzten Probe bleibt bis zur nächsten gültigen Probe erhalten. Automationen mit Vergleichen auf die früheren Texte müssen angepasst werden. Für neue Automationen eignet sich das Attribut `status`.

## pH-Offset ab 0.1.0-alpha.15

Als KH-Quelle die AquaWiz-Alkalinität verwenden. Bei genau einem ReefManager wird der pH-Sensor automatisch erkannt. Bei mehreren Geräten unter „Konfigurieren“ den rohen ReefManager-pH auswählen. Ab alpha.17 entfällt die Auswahl „Originalwasser-pH“. Der Riffwächter liest AquaWiz-pH und pH(O) automatisch über die KH-Quelle. Die biologische Bewertung und die Atemkalkbeobachtung verwenden den ReefManager zur Probenzeit (±60 Sekunden). Bei fehlendem Messwert oder erkannter Kalibrierung entfällt diese pH-Probe. Die pH-Referenz lernt je Quelle und Lichtphase neu. KH- und ΔpH-Verläufe bleiben erhalten.

- **pH-Offset** = ReefManager-pH zur vollen Stunde minus AquaWiz-pH des Originalwassers. Der nächstgelegene Minutenwert darf höchstens 60 Sekunden abweichen. Die Stunde ergibt sich aus dem AquaWiz-Messzeitstempel. KH und pH müssen vom gleichen Gerät und Messzeitpunkt stammen.
- **AquaWiz Offset eingeben** zeigt dieselbe Differenz mit Vorzeichen. Bei 7,80 im Becken und 8,00 im AquaWiz beträgt die zusätzliche Eingabe −0,20. Nur einmal pro frischer Messung anwenden. Nach zwei Stunden verfällt das Messpaar. Der bisherige korrigierte Sensor entfällt. Alte Verlaufspunkte des numerischen Offsets hatten das umgekehrte Vorzeichen.

Nach Installation auf die nächste volle Stunde und das zugehörige Ergebnis warten. Wenn das Gerät nur die Abschlusszeit meldet und die Messung über die Stundengrenze hinaus dauert, lässt sich die tatsächliche Entnahmestunde daraus nicht sicher ermitteln. Die Korrektur dient nur der Anzeige. Geräte, Lernwerte und Warnlogik bleiben unverändert.

## Speicherverwaltung ab 0.1.0-alpha.14

Beim ersten Start nach dem Update entfernt der Riffwächter ältere Einzelmessungen aus seinem eigenen Speicher. Wer diese aufheben möchte, sollte vorher ein Backup erstellen. Der Home-Assistant-Recorder bleibt unberührt.

Die Bereinigung läuft beim Laden und zu Beginn jeder neuen UTC-Stunde, auch ohne KH-Messung. Der Minutenpuffer umfasst drei Stunden. Beide Stundenarchive umfassen jeweils 90 Tage einschließlich der laufenden Stunde. Die letzten 28 Nachtbilanzen bleiben erhalten. Tagesstatistiken und Wartungsereignisse bleiben drei Kalenderjahre erhalten. Der Riffwächter behält die aktuelle Konfiguration und alle Versionen, auf die gespeicherte Stundenwerte verweisen.

Unter **Diagnose** findest du drei Sensoren.

- **Speicherbedarf** summiert die Dateigrößen von Hauptspeicherdatei und Minutenpuffer in MB (1 MB = 1.000.000 Bytes). Erste Abfrage nach zehn Sekunden, danach alle fünf Minuten. Bei fehlenden Dateien bleibt der Wert unbekannt.
- **Ältester gespeicherter Messwert** zeigt den frühesten Einzelwert aus Minutenpuffer und Stundenarchiven. Tagesstatistiken zählen separat.
- **Letzte automatische Speicherbereinigung** zeigt den letzten Prüflauf, auch wenn keine Daten abgelaufen waren.

## Rückmeldungen ab 0.1.0-alpha.15

Nach dem Update Home Assistant neu starten und das Dashboard neu laden. Unter „Karte hinzufügen“ die Karte „Riffwächter – Rückmeldungen“ wählen. Bei über die Oberfläche verwalteten Ressourcen wird das JavaScript ab alpha.16 automatisch als Lovelace-Modul eingetragen. Bei YAML-Ressourcen das unten genannte Modul selbst ergänzen. Alternativ eine manuelle Karte anlegen.

```yaml
type: custom:riffwaechter-feedback-card
```

Bei mehreren Becken zusätzlich unter `entity` die Entitäts-ID des gewünschten Sensors „Offene Vermutungen“ angeben. Falls die automatische Registrierung ausfällt, das Modul `/riffwaechter/feedback-card.js?v=16` als Dashboard-Ressource eintragen, sofern der statische Pfad verfügbar ist.

- Die Karte zeigt offene Fälle und den Verlauf. Bestätigen, Verwerfen oder sechs Stunden zurückstellen. Im Verlauf kann die Entscheidung geändert werden. Am Gerät dafür „Vermutung auswählen“ und die drei Tasten verwenden. Die Auswahl am Gerät gilt für alle Nutzer. Die Karte adressiert Ereignis und Version direkt.
- Die letzten 35 Fälle bleiben maximal 1095 Tage erhalten, je Fall bis zu zehn Entscheidungen. Das schließt offene Fälle ein. Die Einschätzung ist heuristisch. Ähnliche bestätigte Kalibrierdauern und Offset-Sprünge erhöhen die Sicherheit nach mindestens drei Rückmeldungen. Häufige Ablehnungen senken sie. Warnungen bleiben unabhängig davon aktiv.
- Beim abrupten Abfall um mindestens 0,45 auf pH 4 oder 7 (je ±0,5) wartet die Erkennung auf die Rückkehr zum Ausgangsbereich innerhalb von 30 Minuten und fünf Minuten Stabilisierung. Währenddessen entfällt die betroffene Offset-Probe. Verwerfen gibt sie zur erneuten Berechnung frei, solange Messpaar und Minutenpuffer noch vorliegen. Ohne Rückkehr endet die Quarantäne. Die Rohwerte der Geräte bleiben erhalten.
- Ein Offset-Sprung um mindestens 0,08 auf ±0,04 oder ein Sprung um mindestens 0,15 ist ein Hinweis auf eine AquaWiz-Korrektur. Eine stabile Folgeprobe stärkt die Vermutung. Bestätigen startet die Driftmessung ab dem neuen Offset. Keine automatische Kalibrierung, keine korrigierten pH-Sensoren.
- Bestätigte große Eingriffe begrenzen das Referenzlernen für 48 Stunden ab dem Ereignis. Ein bestätigter Atemkalkwechsel startet das Beobachtungsfenster neu. Änderungen wirken auf künftige Auswertungen. Bereits berechnete Warnungen, Messhistorien und Dosiermengen werden nicht umgeschrieben. Biologische Hinweise, Nachtmuster, ΔpH und Atemkalkerschöpfung lassen sich bewerten, ohne Alarme abzuschalten.

# Riffwächter

Rein lesende Frühwarnung für Meerwasseraquarien. Entwicklungsstand, noch keine Freigabe für den Betrieb. Keine Gerätesteuerung oder Push-Nachrichten.

## Abnahme

1. Zeitlich eindeutige Proben, quellengetrennte KH-Bilanz und robuste Referenzen. Kein biologischer Stufenwechsel durch eine einzelne Probe. Wiederkehrende Abweichungen innerhalb von 72 Stunden erkennen, sofern Daten und Referenzen ausreichen.
2. HA-Einrichtung, persistenter Zustand und getrennte Anzeigen für Biologie, Datenqualität und Atemkalk. Neustart und Datenlücken dürfen keine neuen Proben erzeugen.
3. Installation prüfen und historische Problemphasen im Beobachtungsmodus auswerten. Problemdaten vom Lernen ausschließen. Benachrichtigungen erst nach Validierung.

Tests lokal mit `python3 -m unittest discover -s tests -v`. CI ausschließlich auf GitHub-gehosteten Runnern bis zur Freigabe.

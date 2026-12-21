# AbholSignal

<!-- portfolio-week: 2026-W52 -->

Die Stiftebox liegt in Fach F2. Der Laden hat die Abholnachricht schon ins
Postfach geschrieben, aber vor der Bestätigung fällt der Versandprozess aus.
Soll er die Nachricht beim nächsten Start noch einmal schicken?

**Ja.** Der Shop wiederholt den Auftrag. Das Postfach erkennt die Bestellung
und zeigt die Nachricht weiterhin nur einmal an. Du kannst diesen Ablauf
lokal durchspielen. Alle Bestellungen sind erfunden, es wird keine E-Mail verschickt.

## In einer Minute ausprobieren

Du brauchst Python 3.12 oder 3.13 mit `sqlite3`. Alles kommt aus der
Standardbibliothek. Installation weiterer Pakete und Build entfallen.
Öffne im Projektordner ein Terminal. Unter Windows kannst du für Python
auch `py -3.12` verwenden. Die Option `-B` verhindert Python-Cachedateien.

```sh
python -B demo.py
python -B -m unittest discover -s tests -v
```

Die Demo verwendet einen freien lokalen Port und zwei temporäre SQLite-Dateien.
Sie liest [die Bestellung B17](beispiele/bereit.json) und entfernt ihre
Daten beim Beenden. Die Tests vergleichen die Ausgabe mit diesem Beispiel.

```text
POST /bereit B17 | 201 | F2
POST /bereit B17 | 200 | F2
POST /bereit B18 | 409 | fach_belegt
Simulierter Abbruch: Bestätigung nach Zustellung verloren
Versand B17: offen | Nachrichten: 1
Versand B17: bestaetigt | Nachrichten: 1
B17 | Stiftebox liegt in Fach F2 bereit.
```

Der zweite Klick für B17 wiederholt nur die erste Zuteilung. B18 muss ein
anderes Fach wählen. Interessant sind die beiden Zeilen nach dem Abbruch.
Zuerst weiß nur das Postfach von der Zustellung. Nach dem Wiederanlauf weiß
auch der Shop Bescheid.

## Lernziel

Bei [KursPlatz](https://github.com/canerconnect/KursPlatz) konkurrierten
zwei HTTP-Anfragen um den letzten Kursplatz. Hier schützt dieselbe Idee
ein Abholfach. Neu ist die Arbeit **über zwei getrennte Datenbanken hinweg**.
Eine Transaktion im Shop kann keinen Schreibvorgang im Postfach bestätigen.

In [abholung.py](abholung.py) kannst du den Ablauf Schritt für Schritt verfolgen.

1. `bereitstellen` reserviert mit `BEGIN IMMEDIATE` den Schreibzugriff.
   Die Fachnummer und der Versandauftrag landen in derselben Transaktion.
   Scheitert der Eintrag in `ausgang`, bleibt das Fach frei.
   Dieses Muster heißt **Transactional Outbox**.
2. `versenden` liest die offenen Aufträge und gibt die Shop-Verbindung frei.
   Erst wenn `zustellen` erfolgreich zurückkehrt, setzt der Shop das
   Bestätigungskennzeichen. Auch zwei gleichzeitig laufende Versender
   können diesen Wechsel pro Auftrag nur einmal verbuchen.
3. `empfangen` schreibt in die zweite Datei. Pro Bestellung gibt es hier
   genau eine Abholnachricht. Ihre Bestellnummer ist deshalb ein geeigneter
   eindeutiger Schlüssel. Gleicher Text wird als Wiederholung akzeptiert.
   Bei abweichendem Text bleibt der Auftrag zur Klärung offen.

**Was ist garantiert?** Ein Auftrag kann mehrmals beim Empfänger ankommen.
Der eindeutige Schlüssel verhindert einen zweiten sichtbaren Eintrag im
lokalen Postfach. Das funktioniert, weil der Empfänger mitmacht. Bei einem
externen Maildienst ohne entsprechende Unterstützung wären Duplikate möglich.
Bei einem Fehler endet der Durchlauf. Starte den Versand nach Behebung erneut.

## Selbst eine Bestellung bereitstellen

Starte die [lokale API](abholsignal.py) in Terminal 1. Sie bindet nur an
`127.0.0.1`. Mit Strg+C beendest du sie. Nach dem Beenden bleiben im Ordner
`daten/` die Dateien `shop.sqlite3` und `postfach.sqlite3` erhalten.
Die drei [Beispielbestellungen](shop.sql) behalten ihre Zuteilung beim Neustart.

```sh
python -B abholsignal.py server --port 8080
```

Öffne Terminal 2 **im selben Verzeichnis**. Verwende unter Windows bei Bedarf
`curl.exe`. Falls Port 8080 belegt ist, ändere ihn in beiden Terminals.

```sh
curl -sS http://127.0.0.1:8080/bestellungen
curl -sS -i -H "Content-Type: application/json" --data-binary "@beispiele/bereit.json" http://127.0.0.1:8080/bereit
curl -sS http://127.0.0.1:8080/postfach
python -B abholsignal.py senden
python -B abholsignal.py senden
curl -sS http://127.0.0.1:8080/postfach
curl -sS http://127.0.0.1:8080/bestellungen
```

In einem frischen Verzeichnis liefert der POST den Status 201. Das Postfach
ist zunächst leer. Der erste Versand bestätigt einen Auftrag, der zweite
null. Danach zeigt das Postfach eine Stiftebox-Nachricht und B17 steht
in der Bestellübersicht mit Fach F2 und Versandstatus `bestaetigt`.

### Schnittstelle und Grenzen

`POST /bereit` erwartet ein UTF-8-JSON-Objekt mit genau zwei Feldern,
z. B. `{"bestellung":"B17","fach":"F2"}`. Gültig sind B mit zwei Ziffern
und eines der Fächer F1, F2 oder F3. Die lokale API benötigt eine eindeutige
`Content-Length` und unterstützt keine gestückelte Übertragung.

| HTTP | Bedeutung |
| --- | --- |
| 201 / 200 | Neu zugeteilt / identische Zuteilung erneut angefragt |
| 400 / 404 | Ungültige Eingabe / unbekannte Bestellung oder Route |
| 409 | Fach belegt oder Bestellung bereits einem anderen Fach zugeteilt |
| 413 / 415 | Mehr als 1024 Byte / falscher Medientyp |
| 503 | Datenbankfehler, etwa eine länger als eine Sekunde gehaltene Schreibsperre |

Das Beispiel hat keine Anmeldung, keine echten Kundendaten und keinen
Hintergrunddienst. Die Fächer bleiben in dieser Übung belegt. Bei mehreren
Benachrichtigungen je Bestellung bräuchte jedes Ereignis eine eigene Kennung.

## Zum Ausprobieren im Code

Suche in [den Tests](tests/test_abholsignal.py) nach
`test_prozessabbruch_nach_zustellung_vor_bestaetigung`. Während die Demo
eine verlorene Antwort simuliert, endet hier ein echter Kindprozess
unmittelbar nach dem Schreiben. Ein neuer Prozess holt die Bestätigung nach.
Ein weiterer Test lässt zwei Versender parallel denselben Auftrag lesen.

**Deine Aufgabe:** Ergänze `GET /ausgang/offen`. Schreibe zuerst einen Test,
der B17 und B18 verschiedenen Fächern zuweist. Lasse die Zustellung für
B18 im Test fehlschlagen. Der Endpunkt soll dann nur `["B18"]` zurückgeben
und nach erfolgreichem Wiederanlauf `[]`. Gib nur Bestellnummern zurück.

## Herkunft

Die Ausgangsversion von Code, Beispieldaten, Anleitung, Tests und
[GitHub Actions](.github/workflows/tests.yml) wurde mit KI erstellt.
Der Workflow prüft Demo und Tests mit Python 3.12 und 3.13.

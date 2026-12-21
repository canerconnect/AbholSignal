"""Ein abgebrochener Versand, vollständig in einem temporären Verzeichnis."""

import json
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory

from abholung import Station
from abholsignal import lokaler_server


def anfrage(port, pfad, daten=None):
    client = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        if daten is None:
            client.request("GET", pfad)
        else:
            client.request(
                "POST", pfad, json.dumps(daten), {"Content-Type": "application/json"}
            )
        antwort = client.getresponse()
        return antwort.status, json.load(antwort)
    finally:
        client.close()


def zeige_stand(port):
    _, auftraege = anfrage(port, "/bestellungen")
    _, post = anfrage(port, "/postfach")
    status = auftraege[0]
    print(f"Versand {status['nr']}: {status['versand']} | Nachrichten: {len(post)}")


def demo():
    beispiel = Path(__file__).parent / "beispiele" / "bereit.json"
    daten = json.loads(beispiel.read_text("utf-8"))
    with TemporaryDirectory() as tmp:
        station = Station(Path(tmp))

        def ohne_bestaetigung(nr, text):
            station.empfangen(nr, text)
            raise ConnectionError("Bestätigung nach Zustellung verloren")

        with lokaler_server(station) as port:
            for auftrag in [daten, daten, dict(daten, bestellung="B18")]:
                status, info = anfrage(port, "/bereit", auftrag)
                ergebnis = info.get("fehler", auftrag["fach"])
                print(f"POST /bereit {auftrag['bestellung']} | {status} | {ergebnis}")

            try:
                station.versenden(ohne_bestaetigung)
            except ConnectionError as fehler:
                print(f"Simulierter Abbruch: {fehler}")
            zeige_stand(port)

            neustart = Station(Path(tmp))
            neustart.versenden(neustart.empfangen)
            zeige_stand(port)
            _, post = anfrage(port, "/postfach")
            print(post[0])


if __name__ == "__main__":
    demo()

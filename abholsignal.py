"""Lokale HTTP-API und separater Versand für AbholSignal."""

import argparse
import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from abholung import Konflikt, Station


def eindeutige_felder(paare):
    daten = dict(paare)
    if len(daten) != len(paare):
        raise ValueError("doppeltes_feld")
    return daten


class Server(ThreadingHTTPServer):
    def __init__(self, station: Station, port: int):
        self.station = station
        super().__init__(("127.0.0.1", port), Anfrage)


class Anfrage(BaseHTTPRequestHandler):
    server: Server
    timeout = 5

    def log_message(self, format, *args):
        pass  # Keine Anfragedaten im Terminal ausgeben.

    def antwort(self, status, daten):
        inhalt = json.dumps(daten, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(inhalt)))
        self.end_headers()
        self.wfile.write(inhalt)

    def fehler(self, status, grund):
        self.antwort(status, {"fehler": grund})

    def do_GET(self):
        station = self.server.station
        try:
            if self.path == "/bestellungen":
                self.antwort(200, station.bestellungen())
            elif self.path == "/postfach":
                self.antwort(200, station.nachrichten())
            else:
                self.fehler(404, "pfad_unbekannt")
        except sqlite3.Error:
            self.fehler(503, "speicher_nicht_verfuegbar")

    def do_POST(self):
        if self.path != "/bereit":
            return self.fehler(404, "pfad_unbekannt")
        if self.headers.get_content_type() != "application/json":
            return self.fehler(415, "json_erwartet")
        laengen = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(laengen) != 1:
            return self.fehler(400, "eindeutige_laenge_noetig")
        wert = laengen[0]
        if not (wert.isascii() and wert.isdigit()):
            return self.fehler(400, "ungueltige_laenge")
        if len(wert) > 4 or int(wert) > 1024:
            return self.fehler(413, "zu_gross")

        try:
            roh = self.rfile.read(int(wert))
            if len(roh) != int(wert):
                return self.fehler(400, "unvollstaendig")
            daten = json.loads(roh.decode("utf-8"), object_pairs_hook=eindeutige_felder)
        except (ValueError, RecursionError):
            return self.fehler(400, "ungueltiges_json")
        if not isinstance(daten, dict) or set(daten) != {"bestellung", "fach"}:
            return self.fehler(400, "felder")

        try:
            neu = self.server.station.bereitstellen(**daten)
        except ValueError as exc:
            return self.fehler(400, str(exc))
        except KeyError:
            return self.fehler(404, "bestellung_unbekannt")
        except Konflikt as exc:
            return self.fehler(409, str(exc))
        except sqlite3.Error:
            return self.fehler(503, "speicher_nicht_verfuegbar")
        self.antwort(201 if neu else 200, daten)


@contextmanager
def lokaler_server(station: Station):
    """Einen freien lokalen Port für Demo und Integrationstests belegen."""
    with Server(station, 0) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    befehle = parser.add_subparsers(dest="befehl", required=True)
    api = befehle.add_parser("server", help="Lokale HTTP-API starten")
    api.add_argument("--port", type=int, default=8080)
    befehle.add_parser("senden", help="Offene Nachrichten einmal zustellen")
    args = parser.parse_args()
    try:
        station = Station(Path("daten"))
        if args.befehl == "senden":
            anzahl = station.versenden(station.empfangen)
            print(f"Neu bestätigt: {anzahl}")
        else:
            with Server(station, args.port) as server:
                print(f"http://127.0.0.1:{server.server_port}/bestellungen", flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        return
    except (OSError, sqlite3.Error, Konflikt) as exc:
        parser.exit(1, f"AbholSignal: {exc}\n")


if __name__ == "__main__":
    main()

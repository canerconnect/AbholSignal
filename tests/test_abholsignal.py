"""Integrationstests mit echten Dateien und HTTP auf einem freien lokalen Port."""

import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from threading import Barrier

from abholung import Konflikt, Station, verbindung
from abholsignal import lokaler_server
from demo import anfrage

WURZEL = Path(__file__).resolve().parents[1]
TEXT = "B17 | Stiftebox liegt in Fach F2 bereit."


def parallel(aktion):
    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(aktion, [0, 1]))


class AbholTest(unittest.TestCase):
    def setUp(self):
        self.ordner = Path(self.enterContext(TemporaryDirectory()))
        self.station = Station(self.ordner / "daten")
        self.port = self.enterContext(lokaler_server(self.station))

    def buchen(self, nr="B17", fach="F2"):
        return anfrage(self.port, "/bereit", {"bestellung": nr, "fach": fach})

    def lesen(self, pfad):
        status, daten = anfrage(self.port, pfad)
        self.assertEqual(status, 200)
        return daten

    def starten(self, datei, *args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", WURZEL / datei, *args],
            cwd=self.ordner, check=True, capture_output=True, encoding="utf-8", timeout=10,
        ).stdout

    def test_vom_fach_bis_ins_postfach(self):
        self.assertEqual(self.buchen(), (201, {"bestellung": "B17", "fach": "F2"}))
        self.assertEqual(self.lesen("/bestellungen")[0]["versand"], "offen")
        self.assertEqual(self.lesen("/postfach"), [])
        self.assertEqual(self.starten("abholsignal.py", "senden"), "Neu bestätigt: 1\n")
        self.assertEqual(self.lesen("/postfach"), [TEXT])
        self.assertEqual(self.buchen()[0], 200)
        self.assertEqual(self.lesen("/bestellungen")[0]["versand"], "bestaetigt")
        self.assertEqual(self.starten("abholsignal.py", "senden"), "Neu bestätigt: 0\n")

    def test_dasselbe_fach_hat_nur_einen_gewinner(self):
        start = Barrier(2, timeout=5)

        def anfordern(index):
            start.wait()
            return self.buchen(["B17", "B18"][index])

        ergebnisse = parallel(anfordern)
        self.assertCountEqual([status for status, _ in ergebnisse], [201, 409])
        sieger = next(d["bestellung"] for status, d in ergebnisse if status == 201)
        zugeteilt = [z["nr"] for z in self.lesen("/bestellungen") if z["fach"] == "F2"]
        self.assertEqual(zugeteilt, [sieger])
        self.assertEqual(self.station.versenden(self.station.empfangen), 1)
        self.assertEqual(len(self.lesen("/postfach")), 1)
        self.assertTrue(self.lesen("/postfach")[0].startswith(sieger + " | "))

    def test_gleichzeitiger_doppelklick(self):
        start = Barrier(2, timeout=5)

        def klicken(_):
            start.wait()
            return self.buchen()[0]

        self.assertCountEqual(parallel(klicken), [201, 200])
        self.assertEqual(self.station.versenden(self.station.empfangen), 1)
        self.assertEqual(self.lesen("/postfach"), [TEXT])

    def test_keine_stille_umleitung(self):
        self.buchen()
        self.assertEqual(self.buchen("B17", "F1"), (409, {"fehler": "bereits_zugeteilt"}))
        self.assertEqual(self.buchen("B18", "F2"), (409, {"fehler": "fach_belegt"}))
        self.assertEqual(self.buchen("B18", "F1")[0], 201)
        self.assertEqual(self.station.versenden(self.station.empfangen), 2)
        self.assertEqual(
            self.lesen("/postfach"), [TEXT, "B18 | Notizheft liegt in Fach F1 bereit."]
        )

    def test_fehler_beim_einreihen_rollt_fachvergabe_zurueck(self):
        with verbindung(self.station.shop) as db:
            db.execute("""
                CREATE TRIGGER stopp BEFORE INSERT ON ausgang
                BEGIN SELECT RAISE(ABORT, 'simulierter Fehler'); END
            """)
        self.assertEqual(self.buchen()[0], 503)
        self.assertIsNone(self.lesen("/bestellungen")[0]["fach"])
        with verbindung(self.station.shop) as db:
            db.execute("DROP TRIGGER stopp")
        self.assertEqual(self.buchen("B18", "F2")[0], 201)
        self.assertEqual(self.station.versenden(self.station.empfangen), 1)

    def test_schreibsperre_und_neuer_versuch(self):
        with verbindung(self.station.shop) as db:
            db.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.buchen(), (503, {"fehler": "speicher_nicht_verfuegbar"}))
        self.assertEqual(self.lesen("/postfach"), [])
        self.assertEqual(self.buchen()[0], 201)
        self.assertEqual(self.station.versenden(self.station.empfangen), 1)
        self.assertEqual(self.lesen("/postfach"), [TEXT])

    def test_prozessabbruch_nach_zustellung_vor_bestaetigung(self):
        self.buchen()
        # Nur der Kindprozess endet abrupt, direkt nach dem Commit im Postfach.
        kind = dedent("""
            import os, sys
            from pathlib import Path
            from abholung import Station

            station = Station(Path(sys.argv[1]))
            def abbrechen(nr, text):
                station.empfangen(nr, text)
                os._exit(37)

            station.versenden(abbrechen)
        """)
        lauf = subprocess.run(
            [sys.executable, "-B", "-c", kind, self.ordner / "daten"],
            cwd=WURZEL, timeout=10,
        )
        self.assertEqual(lauf.returncode, 37)
        self.assertEqual(self.lesen("/postfach"), [TEXT])
        self.assertEqual(self.lesen("/bestellungen")[0]["versand"], "offen")
        self.assertEqual(self.starten("abholsignal.py", "senden"), "Neu bestätigt: 1\n")
        self.assertEqual(self.lesen("/bestellungen")[0]["versand"], "bestaetigt")
        self.assertEqual(self.lesen("/postfach"), [TEXT])

    def test_zwei_versender_sehen_denselben_offenen_auftrag(self):
        self.buchen()
        nach_lesen = Barrier(2, timeout=5)

        def zustellen(nr, text):
            nach_lesen.wait()  # Beide haben den Auftrag vor der ersten Zustellung gelesen.
            self.station.empfangen(nr, text)

        zaehler = parallel(lambda _: self.station.versenden(zustellen))
        self.assertCountEqual(zaehler, [1, 0])
        self.assertEqual(self.lesen("/postfach"), [TEXT])
        self.assertEqual(self.lesen("/bestellungen")[0]["versand"], "bestaetigt")

    def test_ausfall_mitten_im_stapel(self):
        self.buchen()
        self.buchen("B18", "F3")

        def unzuverlaessig(nr, text):
            if nr == "B18":
                raise OSError("Postfach vorübergehend offline")
            self.station.empfangen(nr, text)

        with self.assertRaises(OSError):
            self.station.versenden(unzuverlaessig)
        self.assertEqual(self.lesen("/postfach"), [TEXT])
        status = [z["versand"] for z in self.lesen("/bestellungen")]
        self.assertEqual(status, ["bestaetigt", "offen", None])
        self.assertEqual(self.station.versenden(self.station.empfangen), 1)
        self.assertEqual(len(self.lesen("/postfach")), 2)

    def test_anderer_text_wird_nicht_bestaetigt(self):
        self.buchen()
        self.station.empfangen("B17", "Anderer Inhalt")
        with self.assertRaisesRegex(Konflikt, "abweichender_text"):
            self.station.versenden(self.station.empfangen)
        self.assertEqual(self.lesen("/postfach"), ["Anderer Inhalt"])
        self.assertEqual(self.lesen("/bestellungen")[0]["versand"], "offen")

    def test_unbekannte_bestellung_und_falscher_pfad(self):
        self.assertEqual(self.buchen("B99")[0], 404)
        self.assertEqual(anfrage(self.port, "/unbekannt")[0], 404)
        self.assertEqual(anfrage(self.port, "/unbekannt", {})[0], 404)
        self.assertEqual(self.buchen()[0], 201)

    def test_ungueltige_nutzdaten_hinterlassen_keinen_auftrag(self):
        for nr, fach in [("B1", "F2"), ("B17", "F4"), (True, "F2"), ("B17", ["F2"])]:
            with self.subTest(nr=nr, fach=fach):
                self.assertEqual(self.buchen(nr, fach)[0], 400)
        for daten in [[], {}, {"bestellung": "B17", "fach": "F2", "extra": 0}]:
            self.assertEqual(anfrage(self.port, "/bereit", daten)[0], 400)
        self.assertEqual(self.station.versenden(self.station.empfangen), 0)

    def test_rohdaten_und_groessenlimit(self):
        for body, typ, soll in [
            (b"{}", "text/plain", 415),
            (b"\xff", "application/json", 400),
            (b'{"bestellung":"B17","fach":"F2","fach":"F1"}', "application/json", 400),
            (b"x" * 1025, "application/json", 413),
            (b'{"bestellung":"B17","fach":"F2"}'.ljust(1024), "application/json", 201),
        ]:
            with self.subTest(typ=typ, soll=soll):
                client = HTTPConnection("127.0.0.1", self.port, timeout=5)
                try:
                    client.request("POST", "/bereit", body, {"Content-Type": typ})
                    antwort = client.getresponse()
                    self.assertEqual(antwort.status, soll)
                    self.assertIsInstance(json.load(antwort), dict)
                finally:
                    client.close()

    def test_demo_entspricht_der_readme(self):
        readme = (WURZEL / "README.md").read_text("utf-8")
        soll = readme.split("```text\n", 1)[1].split("```", 1)[0]
        self.assertEqual(self.starten("demo.py"), soll)

"""Fachvergabe und zuverlässige Zustellung zwischen zwei SQLite-Dateien."""

import re
import sqlite3
from collections.abc import Callable
from contextlib import closing, contextmanager
from pathlib import Path


class Konflikt(Exception):
    """Der Auftrag widerspricht einer vorhandenen Zuteilung."""


@contextmanager
def verbindung(datei: Path):
    # Pro Aufruf eine Verbindung. Erst Commit oder Rollback, dann schließen.
    with closing(sqlite3.connect(datei, timeout=1.0)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.row_factory = sqlite3.Row
        yield db


class Station:
    def __init__(self, ordner: Path):
        ordner.mkdir(parents=True, exist_ok=True)
        self.shop = ordner / "shop.sqlite3"
        self.postfach = ordner / "postfach.sqlite3"
        with verbindung(self.shop) as db:
            db.executescript(Path(__file__).with_name("shop.sql").read_text("utf-8"))
        with verbindung(self.postfach) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS eingang (
                    bestellung TEXT PRIMARY KEY NOT NULL,
                    nachricht  TEXT NOT NULL
                )
            """)

    def bereitstellen(self, bestellung: str, fach: str) -> bool:
        """True bei neuer Zuteilung, False bei identischer Wiederholung."""
        if not isinstance(bestellung, str) or not re.fullmatch(r"B[0-9]{2}", bestellung):
            raise ValueError("ungueltige_bestellung")
        if not isinstance(fach, str) or not re.fullmatch(r"F[1-3]", fach):
            raise ValueError("ungueltiges_fach")

        with verbindung(self.shop) as db:
            # Vor der Prüfung den Schreibzugriff anfordern, auch bei parallelen Anfragen.
            db.execute("BEGIN IMMEDIATE")
            zeile = db.execute(
                "SELECT artikel, fach FROM bestellungen WHERE nr = ?", (bestellung,)
            ).fetchone()
            if zeile is None:
                raise KeyError(bestellung)
            if zeile["fach"] == fach:
                return False
            if zeile["fach"] is not None:
                raise Konflikt("bereits_zugeteilt")
            if db.execute("SELECT 1 FROM bestellungen WHERE fach = ?", (fach,)).fetchone():
                raise Konflikt("fach_belegt")

            # Ein gemeinsamer Commit für die Zuteilung und den Versandauftrag.
            db.execute("UPDATE bestellungen SET fach = ? WHERE nr = ?", (fach, bestellung))
            text = f"{bestellung} | {zeile['artikel']} liegt in Fach {fach} bereit."
            db.execute(
                "INSERT INTO ausgang (bestellung, nachricht) VALUES (?, ?)",
                (bestellung, text),
            )
        return True

    def bestellungen(self) -> list[dict]:
        with verbindung(self.shop) as db:
            zeilen = db.execute("""
                SELECT b.nr, b.artikel, b.fach,
                       CASE a.bestaetigt WHEN 0 THEN 'offen'
                                         WHEN 1 THEN 'bestaetigt' END AS versand
                FROM bestellungen b LEFT JOIN ausgang a ON a.bestellung = b.nr
                ORDER BY b.nr
            """)
            return [dict(z) for z in zeilen]

    def empfangen(self, bestellung: str, nachricht: str) -> None:
        """Das Postfach speichert pro Bestellung genau eine Abholnachricht."""
        with verbindung(self.postfach) as db:
            db.execute("""
                INSERT INTO eingang (bestellung, nachricht) VALUES (?, ?)
                ON CONFLICT(bestellung) DO NOTHING
            """, (bestellung, nachricht))
            # Gleicher Schlüssel mit anderem Text wäre kein sicherer Wiederholungsversuch.
            gespeichert = db.execute(
                "SELECT nachricht FROM eingang WHERE bestellung = ?", (bestellung,)
            ).fetchone()
            if gespeichert["nachricht"] != nachricht:
                raise Konflikt("abweichender_text")

    def nachrichten(self) -> list[str]:
        with verbindung(self.postfach) as db:
            zeilen = db.execute("SELECT nachricht FROM eingang ORDER BY bestellung")
            return [zeile["nachricht"] for zeile in zeilen]

    def versenden(self, zustellen: Callable[[str, str], None]) -> int:
        """Einen Durchlauf ausführen. Fehler lassen den Auftrag offen."""
        with verbindung(self.shop) as db:
            offen = db.execute("""
                SELECT bestellung, nachricht FROM ausgang
                WHERE bestaetigt = 0 ORDER BY bestellung
            """).fetchall()

        anzahl = 0
        for nr, text in offen:
            # Beim Kontakt mit dem Empfänger bleibt keine Shopsperre offen.
            zustellen(nr, text)
            # Ein Abbruch an dieser Stelle kann zu einer erneuten Zustellung führen.
            with verbindung(self.shop) as db:
                anzahl += db.execute("""
                    UPDATE ausgang SET bestaetigt = 1
                    WHERE bestellung = ? AND bestaetigt = 0
                """, (nr,)).rowcount
        return anzahl

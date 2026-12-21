-- In diesem Beispiel bleibt jedes zugeteilte Fach bis zum Ende belegt.
BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS bestellungen (
    nr      TEXT PRIMARY KEY NOT NULL,
    artikel TEXT NOT NULL,
    fach    TEXT UNIQUE CHECK (fach IN ('F1', 'F2', 'F3'))
);

CREATE TABLE IF NOT EXISTS ausgang (
    bestellung TEXT PRIMARY KEY NOT NULL REFERENCES bestellungen(nr),
    nachricht  TEXT NOT NULL,
    bestaetigt INTEGER NOT NULL DEFAULT 0 CHECK (bestaetigt IN (0, 1))
);

-- Ein Neustart darf bestehende Zuteilungen nie zurücksetzen.
INSERT INTO bestellungen (nr, artikel) VALUES
    ('B17', 'Stiftebox'),
    ('B18', 'Notizheft'),
    ('B19', 'Malkasten')
ON CONFLICT(nr) DO NOTHING;

COMMIT;

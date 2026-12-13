"""Base de données SQLite de l'alarme.

Création des tables (sans risque si elles existent déjà) :
    python database.py

L'application appelle aussi init_db() à chaque démarrage.
Les dates sont enregistrées en UTC, au format « AAAA-MM-JJ HH:MM:SS ».
"""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from flask import current_app, g

DEFAULT_PATH = Path(__file__).resolve().parent / "instance" / "alarme.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT    NOT NULL,
    pin_hash      TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Badges RFID. Un seul pour l'instant, mais la table en accepte plusieurs.
-- user_id devient NULL si l'utilisateur est supprimé : le badge n'est plus associé.
CREATE TABLE IF NOT EXISTS badge (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    uid        TEXT    NOT NULL UNIQUE,
    user_id    INTEGER REFERENCES users (id) ON DELETE SET NULL,
    active     INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Historique : table events, créée par EVENTS_TABLE ci-dessous.

-- Réglages : une seule ligne, forcée par id = 1.
-- last_board_contact : dernière requête reçue de la carte (NULL = jamais).
-- alarm_ringing : 1 = l'alarme sonne (la carte fera sonner le buzzer).
-- alarm_ringing_since : heure précise du déclenchement (avec les microsecondes),
-- pour faire sonner l'alarme au moins 5 secondes avant de pouvoir l'arrêter.
-- badge_enroll_until : fin du mode enregistrement d'un nouveau badge (NULL = inactif),
-- badge_enroll_user_id : utilisateur qui a lancé ce mode, à qui le badge sera associé.
CREATE TABLE IF NOT EXISTS settings (
    id                     INTEGER PRIMARY KEY CHECK (id = 1),
    alarm_active           INTEGER NOT NULL DEFAULT 1 CHECK (alarm_active IN (0, 1)),
    presence_limit_seconds INTEGER NOT NULL DEFAULT 30 CHECK (presence_limit_seconds > 0),
    last_board_contact     TEXT,
    alarm_ringing          INTEGER NOT NULL DEFAULT 0 CHECK (alarm_ringing IN (0, 1)),
    alarm_ringing_since    TEXT,
    badge_enroll_until     TEXT,
    badge_enroll_user_id   INTEGER REFERENCES users (id) ON DELETE SET NULL
);

INSERT OR IGNORE INTO settings (id) VALUES (1);

-- Demandes de réinitialisation du mot de passe (« Mot de passe oublié ? »).
-- Seul le hash du jeton est stocké : le jeton lui-même n'existe que dans l'email.
-- used = 1 : jeton utilisé, ou annulé par une demande plus récente.
-- created_at sert à limiter le nombre de demandes.
CREATE TABLE IF NOT EXISTS password_resets (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash TEXT    NOT NULL UNIQUE,
    expires_at TEXT    NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0 CHECK (used IN (0, 1)),
    created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS password_resets_user ON password_resets (user_id, created_at);

-- Essais de code PIN ratés, par utilisateur, pour bloquer après trop d'échecs.
-- locked_until : fin du blocage (NULL = pas bloqué).
CREATE TABLE IF NOT EXISTS pin_attempts (
    user_id      INTEGER PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    failures     INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);
"""


# Types d'événements acceptés par la table events.
# settings_change : modification des paramètres (badge, durée de présence).
EVENT_TYPES = ("badge_entry", "app_entry", "alarm_on", "alarm_off",
               "intrusion", "suspicious_presence", "settings_change")

# Historique. user_id est NULL pour les événements sans utilisateur connu
# (intrusion, présence suspecte).
EVENTS_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    type       TEXT    NOT NULL CHECK (type IN ({types})),
    user_id    INTEGER REFERENCES users (id) ON DELETE SET NULL,
    created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    details    TEXT
);
"""
EVENTS_INDEX = "CREATE INDEX IF NOT EXISTS events_created_at ON events (created_at);"


def events_table_sql(name="events"):
    return EVENTS_TABLE.format(name=name, types=", ".join(f"'{t}'" for t in EVENT_TYPES))


# ---------- Dates ----------
# Toujours en UTC et au format de CURRENT_TIMESTAMP (« AAAA-MM-JJ HH:MM:SS »),
# pour que les dates écrites par SQLite et par Python se comparent sans conversion.
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def utc_now():
    return datetime.now(timezone.utc)


def to_db(moment):
    return moment.astimezone(timezone.utc).strftime(DATE_FORMAT)


def to_db_precise(moment):
    """Comme to_db, avec les microsecondes : pour mesurer des durées de quelques secondes."""
    return moment.astimezone(timezone.utc).strftime(DATE_FORMAT + ".%f")


def from_db(text):
    """Lit une date de la base, avec ou sans microsecondes."""
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def connect(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row  # accès aux colonnes par leur nom
    connection.execute("PRAGMA foreign_keys = ON")  # désactivé par défaut dans SQLite
    return connection


# Colonnes ajoutées après la création des premières bases :
# CREATE TABLE IF NOT EXISTS ne modifie pas une table qui existe déjà.
MIGRATIONS = [
    ("settings", "alarm_ringing",
     "INTEGER NOT NULL DEFAULT 0 CHECK (alarm_ringing IN (0, 1))"),
    ("settings", "badge_enroll_until", "TEXT"),
    ("settings", "alarm_ringing_since", "TEXT"),
    ("settings", "badge_enroll_user_id", "INTEGER REFERENCES users (id) ON DELETE SET NULL"),
]


def migrate_event_types(connection):
    """Ajoute les nouveaux types d'événements à une table events déjà créée.

    SQLite ne sait pas modifier une contrainte CHECK : on crée une nouvelle table,
    on y recopie tous les événements (mêmes id), puis elle remplace l'ancienne.
    Le tout dans une transaction : en cas d'erreur, rien n'est modifié."""
    current = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'events'"
    ).fetchone()["sql"]
    if all(f"'{t}'" in current for t in EVENT_TYPES):
        return
    connection.executescript(
        "BEGIN;"
        + events_table_sql("events_new")
        + "INSERT INTO events_new (id, type, user_id, created_at, details) "
          "SELECT id, type, user_id, created_at, details FROM events;"
        + "DROP TABLE events;"
        + "ALTER TABLE events_new RENAME TO events;"
        + EVENTS_INDEX
        + "COMMIT;"
    )


def init_db(path=DEFAULT_PATH):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as connection:
        connection.executescript(SCHEMA + events_table_sql() + EVENTS_INDEX)
        for table, column, definition in MIGRATIONS:
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if column not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        connection.commit()
        migrate_event_types(connection)


def get_db():
    """Connexion de la requête en cours, ouverte au premier besoin."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(exception=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


if __name__ == "__main__":
    init_db()
    print(f"Base de données prête : {DEFAULT_PATH}")

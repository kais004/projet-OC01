"""Badge RFID : format des UID, mode enregistrement et traitement d'un scan.

Sans Flask : utilisé par app.py (écran Paramètres et route /api/badge de la carte).
"""
import re
from datetime import timedelta

import database

ENROLL_DURATION = timedelta(seconds=30)  # durée du mode enregistrement

# UID d'un badge RFID : 4, 7 ou 10 octets, en hexadécimal (8 à 20 caractères)
UID_PATTERN = re.compile(r"(?:[0-9A-F]{2}){4,10}")


def normalize_uid(text):
    """« 3a:f2 91-0c » -> « 3AF2910C ». Renvoie None si ce n'est pas un UID valide."""
    uid = re.sub(r"[\s:-]", "", text or "").upper()
    return uid if UID_PATTERN.fullmatch(uid) else None


def format_uid(uid):
    """« 3AF2910C » -> « 3A F2 91 0C », plus lisible à l'écran."""
    return " ".join(uid[i:i + 2] for i in range(0, len(uid), 2))


def current_badge(db):
    """Le badge du système (un seul pour l'instant), ou None."""
    return db.execute(
        "SELECT id, uid, user_id, active, created_at FROM badge ORDER BY id DESC LIMIT 1"
    ).fetchone()


def enroll_seconds_left(db):
    """Secondes restantes du mode enregistrement (0 = inactif)."""
    until = db.execute("SELECT badge_enroll_until FROM settings WHERE id = 1").fetchone()[0]
    if until is None:
        return 0
    return max(0.0, (database.from_db(until) - database.utc_now()).total_seconds())


def handle_scan(db, uid):
    """Traite un badge passé devant le lecteur.

    En mode enregistrement : le badge remplace l'ancien, le mode s'arrête et
    l'événement « Nouveau badge associé » est enregistré. Renvoie "enrolled".
    Hors de ce mode : renvoie "ignored", et /api/badge traite le badge
    (activer ou désactiver l'alarme).
    """
    db.execute("BEGIN IMMEDIATE")
    settings = db.execute(
        "SELECT badge_enroll_until, badge_enroll_user_id FROM settings WHERE id = 1"
    ).fetchone()
    until = settings["badge_enroll_until"]
    if until is None or database.from_db(until) <= database.utc_now():
        db.rollback()
        return "ignored"

    user_id = settings["badge_enroll_user_id"]
    db.execute("DELETE FROM badge")  # un seul badge : le nouveau remplace l'ancien
    db.execute("INSERT INTO badge (uid, user_id, active) VALUES (?, ?, 1)", (uid, user_id))
    db.execute(
        "UPDATE settings SET badge_enroll_until = NULL, badge_enroll_user_id = NULL WHERE id = 1"
    )
    db.execute(
        "INSERT INTO events (type, user_id, details) VALUES ('settings_change', ?, ?)",
        (user_id, "Nouveau badge associé"),
    )
    db.commit()
    return "enrolled"

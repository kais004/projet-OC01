"""Ajoute des événements de test sur les 10 derniers jours, pour essayer l'Historique
(filtres, regroupement par jour, bouton « Voir plus »).

    python seed_events.py              ajoute 60 événements de test
    python seed_events.py --supprimer  retire tous les événements de test

Les événements de test sont reconnaissables à « (test) » à la fin de leur détail.
Ils ne changent rien d'autre : l'alarme, la sonnerie et la porte restent comme elles sont.
"""
import os
import random
import sys
from contextlib import closing
from datetime import datetime, timedelta

import database

# Même base que l'application (ALARME_DB permet d'en utiliser une autre, comme dans app.py)
DB_PATH = os.environ.get("ALARME_DB", str(database.DEFAULT_PATH))
COUNT = 60
DAYS = 10
TEST_MARK = " (test)"

# (type, utilisateur ?, détail) : un modèle par type d'événement
TEMPLATES = [
    ("badge_entry", True, "Badge, porte ouverte (simulée)"),
    ("app_entry", True, "Code PIN, porte ouverte (simulée)"),
    ("alarm_on", True, "Depuis l'application"),
    ("alarm_off", True, "Depuis l'application"),
    ("intrusion", True, "5 codes PIN incorrects"),
    ("intrusion", False, "Mouvement détecté, alarme activée"),
    ("suspicious_presence", False, "Plus de 30 s devant la porte"),
]


def random_moment(rng):
    """Moment au hasard dans les 10 derniers jours, au moins 15 minutes avant maintenant."""
    now = datetime.now()
    latest = now - timedelta(minutes=15)
    earliest = (now - timedelta(days=DAYS - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    seconds = (latest - earliest).total_seconds()
    return earliest + timedelta(seconds=rng.uniform(0, seconds))


def add(connection):
    user = connection.execute("SELECT id FROM users ORDER BY id LIMIT 1").fetchone()
    if user is None:
        sys.exit("Aucun utilisateur : inscrivez-vous d'abord dans l'application.")

    rng = random.Random()
    # Chaque type au moins une fois aujourd'hui (si l'heure le permet), puis au hasard
    picks = TEMPLATES + [rng.choice(TEMPLATES) for _ in range(COUNT - len(TEMPLATES))]
    rows = []
    for index, (event_type, with_user, details) in enumerate(picks):
        moment = random_moment(rng)
        if index < len(TEMPLATES):  # les premiers : aujourd'hui, entre minuit et maintenant
            midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
            latest = datetime.now() - timedelta(minutes=15)
            if latest > midnight:
                moment = midnight + (latest - midnight) * rng.random()
        rows.append((event_type, user["id"] if with_user else None,
                     database.to_db(moment.astimezone()), details + TEST_MARK))

    rows.sort(key=lambda row: row[2])  # du plus ancien au plus récent
    connection.executemany(
        "INSERT INTO events (type, user_id, created_at, details) VALUES (?, ?, ?, ?)", rows
    )
    connection.commit()
    print(f"{len(rows)} événements de test ajoutés sur les {DAYS} derniers jours.")
    print("Pour les retirer : python seed_events.py --supprimer")


def remove(connection):
    deleted = connection.execute(
        "DELETE FROM events WHERE details LIKE ?", (f"%{TEST_MARK}",)
    ).rowcount
    connection.commit()
    print(f"{deleted} événements de test supprimés.")


def main():
    if not os.path.exists(DB_PATH):
        sys.exit(f"Base introuvable : {DB_PATH}\nLancez d'abord : python app.py")
    with closing(database.connect(DB_PATH)) as connection:
        if "--supprimer" in sys.argv:
            remove(connection)
        else:
            add(connection)


if __name__ == "__main__":
    main()

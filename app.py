"""Application Flask de l'alarme : connexion, inscription, mot de passe oublié, accueil,
entrée sans badge, historique, paramètres, alerte intrusion et API de la carte ESP32.

Lancement : python app.py  puis  http://127.0.0.1:5000
Pour que la carte joigne le serveur par le WiFi : APP_HOST=0.0.0.0 dans le .env.
"""
import hashlib
import hmac
import logging
import math
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from functools import wraps
from typing import NamedTuple

from flask import (Flask, flash, g, get_flashed_messages, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import badges
import database
import emails
from validation import (check_email, check_login_password, check_name,
                        check_new_password, check_pin)

app = Flask(__name__)


def load_secret_key():
    """Clé qui signe le cookie de session : créée une fois, puis réutilisée,
    pour que les utilisateurs restent connectés après un redémarrage."""
    path = database.DEFAULT_PATH.parent / "secret_key"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


app.config.update(
    DATABASE=os.environ.get("ALARME_DB", str(database.DEFAULT_PATH)),
    SECRET_KEY=os.environ.get("SECRET_KEY") or load_secret_key(),
    SESSION_COOKIE_SAMESITE="Lax",  # le cookie n'est pas envoyé par les formulaires d'autres sites
)

database.init_db(app.config["DATABASE"])
app.teardown_appcontext(database.close_db)

# Comparé quand l'email est inconnu : la réponse prend alors le même temps
# que pour un mauvais mot de passe, ce qui ne révèle pas quels emails existent.
DUMMY_HASH = generate_password_hash(secrets.token_hex(16))

BOARD_TIMEOUT = timedelta(seconds=30)  # au-delà, la carte est considérée déconnectée
MAX_PIN_FAILURES = 5
# Une alarme déclenchée sonne au moins 5 secondes : impossible de l'arrêter avant
# (ce délai remplace l'ancien blocage de 5 minutes après 5 mauvais PIN)
RINGING_MIN_DURATION = timedelta(seconds=5)
# Au dernier échec permis, l'alarme se déclenche en plus du blocage
INTRUSION_PIN_REASON = f"{MAX_PIN_FAILURES} codes PIN incorrects"
TRIGGERED_MESSAGE = "Trop d'essais : l'alarme a été déclenchée."
RINGING_STOPPED_NOTE = "Alarme déclenchée arrêtée"  # ajouté au détail de l'événement
RECENT_EVENTS = 5

# Porte : simulation visuelle seulement, aucune commande n'est envoyée à la carte.
# Elle est « ouverte » pendant 10 secondes après la dernière entrée réussie.
DOOR_OPEN_DURATION = timedelta(seconds=10)
DOOR_NOTE = "porte ouverte (simulée)"  # ajouté au détail des événements d'entrée

# Libellés des événements : utilisés par l'accueil et par l'historique
EVENT_LABELS = {
    "badge_entry": "Entrée par badge",
    "app_entry": "Entrée sans badge (app)",
    "alarm_on": "Alarme activée",
    "alarm_off": "Alarme désactivée",
    "intrusion": "Intrusion détectée",
    "suspicious_presence": "Présence suspecte devant la porte",
    "settings_change": "Paramètres modifiés",
}

# Mot de passe oublié : jeton valable 30 minutes, 3 demandes par compte en 15 minutes
RESET_TOKEN_DURATION = timedelta(minutes=30)
RESET_LIMIT = 3
RESET_LIMIT_WINDOW = timedelta(minutes=15)
# Toujours le même message : il ne révèle pas si l'email est inscrit
RESET_SENT_MESSAGE = "Si un compte existe avec cet email, un lien de réinitialisation a été envoyé."


class HideResetTokens(logging.Filter):
    """Masque le jeton dans le journal des requêtes du serveur
    (« GET /reset-password/<jeton> » devient « GET /reset-password/[masqué] »)."""
    pattern = re.compile(r"/reset-password/[^\s\"?#]+")

    def filter(self, record):
        record.msg = self.pattern.sub("/reset-password/[masqué]", str(record.msg))
        if record.args:
            record.args = tuple(self.pattern.sub("/reset-password/[masqué]", a) if isinstance(a, str) else a
                                for a in record.args)
        return True


logging.getLogger("werkzeug").addFilter(HideResetTokens())

# API de la carte : une présence devant la porte n'est signalée qu'une fois par minute
PRESENCE_REPEAT = timedelta(seconds=60)
# Bandeau orange « Présence suspecte » : affiché pendant 2 minutes après la présence
PRESENCE_ALERT_DURATION = timedelta(minutes=2)

# Paramètres : durée de présence devant la porte avant notification (secondes)
PRESENCE_MIN, PRESENCE_MAX = 10, 300

# Historique : 20 événements par page, filtres par type et par période
HISTORY_PAGE_SIZE = 20
HISTORY_TYPES = {
    "tous": None,
    "entrees": ("badge_entry", "app_entry"),
    "alarme": ("alarm_on", "alarm_off"),
    "alertes": ("intrusion", "suspicious_presence"),
}
HISTORY_PERIODS = ("aujourdhui", "7jours", "tout")


# ---------- Dates (format et fuseau définis dans database.py) ----------

utc_now, to_db, from_db = database.utc_now, database.to_db, database.from_db


def to_iso(text):
    """Date de la base -> format ISO avec « Z », que le navigateur convertit en heure locale.
    Les microsecondes éventuelles sont réduites aux millisecondes, lues par tous les navigateurs."""
    if not text:
        return None
    date, _, fraction = text.partition(".")
    return date.replace(" ", "T") + (f".{fraction[:3]}" if fraction else "") + "Z"


def plural(count, word):
    return f"{count} {word}{'s' if count > 1 else ''}"


# ---------- Utilisateur connecté ----------

def load_user():
    user_id = session.get("user_id")
    if user_id is None:
        return None
    user = database.get_db().execute(
        "SELECT id, name, pin_hash FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if user is None:  # compte supprimé entre-temps
        session.clear()
    return user


# Page où revenir après la connexion : seulement un chemin de l'app (« /alerte »),
# jamais une adresse d'un autre site (« //site.com », « https://… »)
SAFE_NEXT = re.compile(r"/[A-Za-z0-9_\-/]*")


def safe_next(value):
    if value and SAFE_NEXT.fullmatch(value) and not value.startswith("//"):
        return value
    return None


def login_required(view):
    """Pour les pages : renvoie vers la connexion si personne n'est connecté,
    en retenant la page demandée (par ex. /alerte depuis l'email d'alerte)."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        g.user = load_user()
        if g.user is None:
            wanted = request.path if request.method == "GET" else None
            return redirect(url_for("login", next=safe_next(wanted)))
        return view(*args, **kwargs)
    return wrapped


def api_login_required(view):
    """Pour les routes appelées par le JavaScript : répond en JSON avec le code 401."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        g.user = load_user()
        if g.user is None:
            return jsonify(ok=False, message="Session expirée. Reconnectez-vous."), 401
        return view(*args, **kwargs)
    return wrapped


# ---------- État de l'alarme ----------

def get_status(db):
    """État de l'alarme, de la carte et derniers événements, prêts pour le JSON."""
    settings = db.execute(
        "SELECT alarm_active, alarm_ringing, last_board_contact FROM settings WHERE id = 1"
    ).fetchone()
    last_contact = settings["last_board_contact"]
    connected = last_contact is not None and utc_now() - from_db(last_contact) < BOARD_TIMEOUT

    rows = db.execute(
        f"{EVENTS_SELECT} ORDER BY e.created_at DESC, e.id DESC LIMIT ?", (RECENT_EVENTS,)
    ).fetchall()

    return {
        "alarm_active": bool(settings["alarm_active"]),
        **get_alert(db, settings["alarm_ringing"]),
        "board": {"connected": connected, "last_contact": to_iso(last_contact)},
        "door": get_door(db),
        "events": [event_to_json(row) for row in rows],
    }


def ringing_state(db):
    """(l'alarme sonne, heure du déclenchement, secondes avant de pouvoir l'arrêter).
    Heure du déclenchement : settings.alarm_ringing_since, sinon la dernière intrusion
    (par ex. alarme déclenchée à la main dans la base)."""
    row = db.execute(
        "SELECT alarm_ringing, alarm_ringing_since FROM settings WHERE id = 1"
    ).fetchone()
    if not row["alarm_ringing"]:
        return False, None, 0.0
    since = row["alarm_ringing_since"]
    if since is None:
        last = db.execute(
            "SELECT created_at FROM events WHERE type = 'intrusion' "
            "ORDER BY created_at DESC, id DESC LIMIT 1"
        ).fetchone()
        since = last["created_at"] if last else None
    if since is None:
        return True, None, 0.0
    wait = (from_db(since) + RINGING_MIN_DURATION - utc_now()).total_seconds()
    return True, since, max(0.0, wait)


def get_alert(db, ringing=None):
    """État de l'alerte :
    - alarm_ringing : l'alarme sonne
    - ringing_reason, ringing_since : cause et heure de l'alerte en cours (sinon None)
    - stop_available_in : secondes avant de pouvoir l'arrêter (0 = possible)
    - last_intrusion_at : heure de la dernière intrusion, même terminée
    - presence_alert : présence suspecte des 2 dernières minutes (bandeau orange), sinon None
    Utilisé par /status, par l'écran Alerte et par les bandeaux de toutes les pages."""
    ringing, since, wait = ringing_state(db)
    last = db.execute(
        "SELECT details, created_at FROM events WHERE type = 'intrusion' "
        "ORDER BY created_at DESC, id DESC LIMIT 1"
    ).fetchone()
    presence = db.execute(
        "SELECT id, created_at, details FROM events WHERE type = 'suspicious_presence' "
        "ORDER BY created_at DESC, id DESC LIMIT 1"
    ).fetchone()
    recent_presence = presence and utc_now() - from_db(presence["created_at"]) < PRESENCE_ALERT_DURATION
    return {
        "alarm_ringing": ringing,
        "ringing_reason": last["details"] if ringing and last else None,
        "ringing_since": to_iso(since) if ringing else None,
        "stop_available_in": round(wait, 1),
        "last_intrusion_at": to_iso(last["created_at"]) if last else None,
        "presence_alert": {
            "id": presence["id"],
            "at": to_iso(presence["created_at"]),
            "details": presence["details"],
        } if recent_presence else None,
    }


@app.context_processor
def inject_alert():
    """Le bandeau d'alerte (templates/_alert_banner.html) s'affiche dès le chargement
    de chaque page connectée, sans attendre le premier appel à /status."""
    if g.get("user") is None:
        return {}
    return {"alert": get_alert(database.get_db())}


# Requête commune à l'accueil et à l'historique (il reste à ajouter WHERE, ORDER BY, LIMIT)
EVENTS_SELECT = """SELECT e.id, e.type, e.created_at, e.details, u.name AS user_name
                   FROM events AS e
                   LEFT JOIN users AS u ON u.id = e.user_id"""


def event_to_json(row):
    """Un événement pour home.js et historique.js : libellé en français, date ISO en UTC."""
    return {
        "id": row["id"],
        "type": row["type"],
        "label": EVENT_LABELS[row["type"]],
        "user": row["user_name"],
        "details": row["details"],
        "at": to_iso(row["created_at"]),
    }


def get_door(db):
    """État de la porte simulée, calculé d'après la dernière entrée (badge ou app) :
    pas de table dédiée. seconds_left permet à l'écran de la refermer à l'heure."""
    row = db.execute(
        """SELECT created_at FROM events
           WHERE type IN ('app_entry', 'badge_entry')
           ORDER BY created_at DESC, id DESC
           LIMIT 1"""
    ).fetchone()
    if row is None:
        return {"open": False, "seconds_left": 0}
    left = (DOOR_OPEN_DURATION - (utc_now() - from_db(row["created_at"]))).total_seconds()
    return {"open": left > 0, "seconds_left": round(max(0.0, left), 1)}


def add_event(db, event_type, user_id, details=None):
    db.execute(
        "INSERT INTO events (type, user_id, details) VALUES (?, ?, ?)",
        (event_type, user_id, details),
    )


def alarm_response(db, message, ok=True, http_status=200):
    """Réponse des routes /alarm : message à afficher et état à jour de l'écran."""
    body = {"ok": ok, "message": message, "status": get_status(db)}
    db.commit()  # termine la transaction, même quand rien n'a changé
    return jsonify(body), http_status


def wait_message(seconds):
    return (f"L'alarme ne peut pas être arrêtée avant {RINGING_MIN_DURATION.seconds} secondes "
            f"(encore {max(1, math.ceil(seconds))} s).")


class PinResult(NamedTuple):
    ok: bool            # PIN accepté, ou alarme déjà désactivée et silencieuse
    changed: bool       # l'alarme vient d'être désactivée ou arrêtée
    error: str = ""     # message à afficher quand ok est faux
    http_status: int = 200
    triggered: bool = False  # trop d'échecs : l'alarme vient de se déclencher


def disarm_with_pin(db, user, pin, event_type, details):
    """Vérifie le PIN puis désactive l'alarme. Partagé par l'accueil (alarm_off)
    et l'écran Entrée sans badge (app_entry) : ils utilisent le même compteur
    d'essais, donc les échecs sur les deux écrans s'additionnent.

    Ouvre une transaction que l'appelant doit terminer par db.commit()."""
    # Le compteur d'essais est lu puis modifié dans la même transaction :
    # deux requêtes envoyées en même temps ne peuvent pas contourner la limite.
    db.execute("BEGIN IMMEDIATE")

    settings = db.execute(
        "SELECT alarm_active, alarm_ringing FROM settings WHERE id = 1"
    ).fetchone()
    ringing = bool(settings["alarm_ringing"])
    # Rien à faire seulement si l'alarme est désactivée ET ne sonne pas :
    # une alarme qui sonne demande le PIN, même si elle est déjà désactivée.
    if not settings["alarm_active"] and not ringing:
        return PinResult(ok=True, changed=False)

    result = verify_pin(db, user, pin)
    if not result.ok:
        return result

    # Bon PIN : alarme désactivée, sonnerie arrêtée
    db.execute("UPDATE settings SET alarm_active = 0, alarm_ringing = 0, "
               "alarm_ringing_since = NULL WHERE id = 1")
    if ringing:
        details = f"{details} · {RINGING_STOPPED_NOTE}" if details else RINGING_STOPPED_NOTE
    add_event(db, event_type, user["id"], details)
    return PinResult(ok=True, changed=True)


def verify_pin(db, user, pin):
    """Vérifie le PIN avec le compteur d'essais commun à tous les écrans :
    5 échecs déclenchent l'alarme et remettent le compteur à zéro. Un bon PIN remet
    aussi le compteur à zéro. À appeler dans une transaction (BEGIN IMMEDIATE).

    Une alarme déclenchée sonne au moins 5 secondes : pendant ce délai, le PIN
    n'est pas vérifié et l'essai ne compte pas."""
    ringing, _, wait = ringing_state(db)
    if ringing and wait > 0:
        return PinResult(False, False, wait_message(wait), 429)

    # Un PIN mal formé (pas 4 chiffres) ne compte pas comme un essai
    error = check_pin(pin)
    if error:
        return PinResult(False, False, error, 400)

    if not check_password_hash(user["pin_hash"], pin):
        row = db.execute(
            "SELECT failures FROM pin_attempts WHERE user_id = ?", (user["id"],)
        ).fetchone()
        failures = (row["failures"] if row else 0) + 1
        if failures >= MAX_PIN_FAILURES:
            # L'alarme sonne (la carte lira alarm_ringing) et le compteur repart à zéro.
            # L'heure précise du déclenchement fixe le délai de 5 secondes.
            failures = 0
            db.execute("UPDATE settings SET alarm_ringing = 1, alarm_ringing_since = ? WHERE id = 1",
                       (database.to_db_precise(utc_now()),))
            add_event(db, "intrusion", user["id"], INTRUSION_PIN_REASON)
            result = PinResult(False, False, TRIGGERED_MESSAGE, 429, triggered=True)
        else:
            left = MAX_PIN_FAILURES - failures
            result = PinResult(False, False,
                               f"PIN incorrect, {plural(left, 'essai')} restant{'s' if left > 1 else ''}.", 403)
        db.execute(
            """INSERT INTO pin_attempts (user_id, failures, locked_until) VALUES (?, ?, NULL)
               ON CONFLICT (user_id) DO UPDATE
               SET failures = excluded.failures, locked_until = NULL""",
            (user["id"], failures),
        )
        return result

    db.execute("DELETE FROM pin_attempts WHERE user_id = ?", (user["id"],))  # essais oubliés
    return PinResult(ok=True, changed=False)


# ---------- Pages ----------

@app.get("/")
def index():
    return redirect(url_for("home" if "user_id" in session else "login"))


@app.get("/login")
def login():
    next_page = safe_next(request.args.get("next"))
    if "user_id" in session:
        return redirect(next_page or url_for("home"))
    success = get_flashed_messages(category_filter=["success"])
    email = get_flashed_messages(category_filter=["email"])
    return render_template("login.html", success=success[0] if success else "",
                           email=email[0] if email else "", next=next_page or "")


@app.post("/login")
def login_post():
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "").strip()
    next_page = safe_next(request.form.get("next"))

    def fail(message, status):
        return render_template("login.html", error=message, email=email,
                               next=next_page or ""), status

    error = check_email(email) or check_login_password(password)
    if error:
        return fail(error, 400)

    user = database.get_db().execute(
        "SELECT id, password_hash FROM users WHERE email = ?", (email,)
    ).fetchone()
    password_ok = check_password_hash(user["password_hash"] if user else DUMMY_HASH, password)

    if user is None or not password_ok:
        return fail("Email ou mot de passe incorrect.", 401)

    session.clear()  # nouvelle session à chaque connexion
    session["user_id"] = user["id"]
    # Retour à la page demandée avant la connexion (par ex. /alerte depuis l'email)
    return redirect(next_page or url_for("home"))


@app.post("/signup")
def signup():
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "").strip()
    pin = request.form.get("pin", "").strip()

    def fail(message, status=400):
        return render_template("login.html", signup_error=message,
                               name=name, signup_email=email), status

    error = (check_name(name) or check_email(email)
             or check_new_password(password) or check_pin(pin))
    if error:
        return fail(error)

    db = database.get_db()
    taken_message = "Un compte existe déjà avec cet email."
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        return fail(taken_message, 409)

    try:
        db.execute(
            "INSERT INTO users (name, email, password_hash, pin_hash) VALUES (?, ?, ?, ?)",
            (name, email, generate_password_hash(password), generate_password_hash(pin)),
        )
        db.commit()
    except sqlite3.IntegrityError:
        # Deux inscriptions simultanées avec le même email : la base refuse la seconde
        return fail(taken_message, 409)

    flash("Compte créé. Vous pouvez maintenant vous connecter.", "success")
    flash(email, "email")  # pré-remplit le champ Email de la connexion
    return redirect(url_for("login"))


# ---------- Mot de passe oublié ----------

def hash_token(token):
    """Empreinte du jeton, seule chose stockée en base. Le jeton est long et aléatoire :
    un hachage rapide suffit (pas besoin d'un hachage lent comme pour un mot de passe)."""
    return hashlib.sha256(token.encode()).hexdigest()


def find_reset(db, token):
    """Demande valide pour ce jeton (ni utilisée, ni annulée, ni expirée), ou None."""
    if not token or len(token) > 200:
        return None
    return db.execute(
        """SELECT r.id, r.user_id, u.email
           FROM password_resets AS r
           JOIN users AS u ON u.id = r.user_id
           WHERE r.token_hash = ? AND r.used = 0 AND r.expires_at > ?""",
        (hash_token(token), to_db(utc_now())),
    ).fetchone()


@app.get("/forgot-password")
def forgot_password():
    sent = get_flashed_messages(category_filter=["reset_sent"])
    return render_template("forgot_password.html", sent=sent[0] if sent else "")


@app.post("/forgot-password")
def forgot_password_post():
    email = request.form.get("email", "").strip().lower()
    error = check_email(email)
    if error:
        return render_template("forgot_password.html", error=error, email=email), 400

    db = database.get_db()
    user = db.execute("SELECT id, name, email FROM users WHERE email = ?", (email,)).fetchone()
    if user is not None:
        db.execute("BEGIN IMMEDIATE")
        recent = db.execute(
            "SELECT COUNT(*) FROM password_resets WHERE user_id = ? AND created_at > ?",
            (user["id"], to_db(utc_now() - RESET_LIMIT_WINDOW)),
        ).fetchone()[0]
        if recent >= RESET_LIMIT:
            db.rollback()
            app.logger.warning("Mot de passe oublié : limite de %d demandes en %d minutes atteinte "
                               "(utilisateur %s), aucun email envoyé.", RESET_LIMIT,
                               RESET_LIMIT_WINDOW.seconds // 60, user["id"])
        else:
            token = secrets.token_urlsafe(32)  # 256 bits aléatoires
            # Une nouvelle demande annule les liens précédents
            db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ? AND used = 0",
                       (user["id"],))
            db.execute(
                "INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (?, ?, ?)",
                (user["id"], hash_token(token), to_db(utc_now() + RESET_TOKEN_DURATION)),
            )
            db.commit()
            emails.send_password_reset(user, token)

    # Même réponse que l'email existe ou non (redirection : pas de double envoi en rechargeant)
    flash(RESET_SENT_MESSAGE, "reset_sent")
    return redirect(url_for("forgot_password"))


@app.get("/reset-password/<token>")
def reset_password(token):
    reset = find_reset(database.get_db(), token)
    if reset is None:
        return render_template("reset_password.html", valid=False), 410
    return render_template("reset_password.html", valid=True, token=token, email=reset["email"])


@app.post("/reset-password/<token>")
def reset_password_post(token):
    password = request.form.get("password", "").strip()
    confirm = request.form.get("password_confirm", "").strip()

    db = database.get_db()
    db.execute("BEGIN IMMEDIATE")  # le jeton ne peut servir qu'une fois, même en double clic
    reset = find_reset(db, token)
    if reset is None:
        db.rollback()
        return render_template("reset_password.html", valid=False), 410

    error = check_new_password(password)
    if not error and not confirm:
        error = "Confirmez votre mot de passe."
    elif not error and confirm != password:
        error = "Les mots de passe ne sont pas identiques."
    if error:
        db.rollback()
        return render_template("reset_password.html", valid=True, token=token,
                               email=reset["email"], error=error), 400

    # Nouveau mot de passe haché ; le code PIN ne change pas.
    # Tous les liens de l'utilisateur deviennent inutilisables.
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?",
               (generate_password_hash(password), reset["user_id"]))
    db.execute("UPDATE password_resets SET used = 1 WHERE user_id = ?", (reset["user_id"],))
    db.commit()

    flash("Mot de passe modifié, vous pouvez vous connecter.", "success")
    flash(reset["email"], "email")  # pré-remplit le champ Email de la connexion
    return redirect(url_for("login"))


@app.get("/home")
@login_required
def home():
    return render_template("home.html", name=g.user["name"],
                           status=get_status(database.get_db()))


@app.get("/alerte")
@login_required
def alert():
    """Écran Alerte intrusion. L'arrêt passe par POST /alarm/off (même vérification
    du PIN que partout), et l'état se met à jour avec /status."""
    return render_template("alerte.html", status=get_status(database.get_db()))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- Routes appelées par home.js ----------

@app.get("/status")
@api_login_required
def status():
    return jsonify(get_status(database.get_db()))


@app.post("/alarm/on")
@api_login_required
def alarm_on():
    db = database.get_db()
    db.execute("BEGIN IMMEDIATE")  # une seule modification de l'alarme à la fois
    changed = db.execute(
        "UPDATE settings SET alarm_active = 1 WHERE id = 1 AND alarm_active = 0"
    ).rowcount
    if not changed:
        return alarm_response(db, "L'alarme est déjà activée.")

    add_event(db, "alarm_on", g.user["id"], "Depuis l'application")
    return alarm_response(db, "Alarme activée.")


@app.post("/alarm/off")
@api_login_required
def alarm_off():
    db = database.get_db()
    result = disarm_with_pin(db, g.user, request.form.get("pin", "").strip(),
                             "alarm_off", "Depuis l'application")
    if not result.ok:
        response = alarm_response(db, result.error, False, result.http_status)  # enregistre
        if result.triggered:
            emails.send_intrusion_alert(g.user, INTRUSION_PIN_REASON)
        return response
    return alarm_response(db, "Alarme désactivée." if result.changed
                          else "L'alarme est déjà désactivée.")


# ---------- Entrée sans badge ----------

ENTRY_DONE = "Alarme désactivée, porte ouverte, vous pouvez entrer."
ALREADY_OFF = "L'alarme est déjà désactivée, vous pouvez entrer."


def wants_json():
    """Vrai quand l'envoi vient de entree.js (fetch), faux pour un formulaire classique."""
    return request.accept_mimetypes.best_match(["text/html", "application/json"]) == "application/json"


@app.get("/entree")
@login_required
def entry():
    db = database.get_db()
    settings = db.execute(
        "SELECT alarm_active, alarm_ringing FROM settings WHERE id = 1"
    ).fetchone()
    return render_template("entree.html", alarm_active=bool(settings["alarm_active"]),
                           alarm_ringing=bool(settings["alarm_ringing"]))


@app.post("/entree")
@login_required
def entry_post():
    db = database.get_db()
    user = g.user
    result = disarm_with_pin(db, user, request.form.get("pin", "").strip(),
                             "app_entry", f"Code PIN, {DOOR_NOTE}")
    message = result.error or (ENTRY_DONE if result.changed else ALREADY_OFF)
    status = get_status(db)
    db.commit()

    if result.changed:
        emails.send_entry_confirmation(user, method="app")
    if result.triggered:
        emails.send_intrusion_alert(user, INTRUSION_PIN_REASON)

    if wants_json():
        return jsonify(ok=result.ok, message=message, status=status,
                       door_opened=result.changed,
                       redirect=url_for("home") if result.ok else None), result.http_status

    # Sans JavaScript : la page affiche le résultat, puis retourne à l'accueil si c'est réussi
    return render_template(
        "entree.html",
        alarm_active=status["alarm_active"],
        alarm_ringing=status["alarm_ringing"],
        error="" if result.ok else message,
        success=message if result.ok else "",
        door_opened=result.changed,
    ), result.http_status


# ---------- Historique ----------

def period_start(period):
    """Début de la période, au format de la base (UTC), ou None pour « Tout ».
    Les journées commencent à minuit, heure locale du serveur."""
    if period == "tout":
        return None
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "7jours":
        midnight -= timedelta(days=6)  # aujourd'hui et les 6 jours précédents
    return to_db(midnight.astimezone())  # astimezone() tient compte du changement d'heure


@app.get("/historique")
@login_required
def history():
    # Filtres cochés au chargement : ceux de l'adresse s'ils sont valides
    selected_type = request.args.get("type", "tous")
    selected_period = request.args.get("periode", "tout")
    return render_template(
        "historique.html",
        selected_type=selected_type if selected_type in HISTORY_TYPES else "tous",
        selected_period=selected_period if selected_period in HISTORY_PERIODS else "tout",
    )


@app.get("/historique/data")
@api_login_required
def history_data():
    type_filter = request.args.get("type", "tous")
    period = request.args.get("periode", "tout")
    page_text = request.args.get("page", "1")
    if (type_filter not in HISTORY_TYPES or period not in HISTORY_PERIODS
            or not page_text.isdigit() or not 1 <= int(page_text) <= 100_000):
        return jsonify(ok=False, message="Filtre ou page non valide."), 400
    page = int(page_text)

    # La requête n'assemble que des morceaux fixes et des « ? » :
    # les valeurs passent toutes en paramètres.
    conditions, params = [], []
    types = HISTORY_TYPES[type_filter]
    if types:
        conditions.append(f"e.type IN ({', '.join('?' * len(types))})")
        params.extend(types)
    start = period_start(period)
    if start:
        conditions.append("e.created_at >= ?")
        params.append(start)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    # Un événement de plus que la page : s'il existe, le bouton « Voir plus » s'affiche
    rows = database.get_db().execute(
        f"{EVENTS_SELECT} {where} ORDER BY e.created_at DESC, e.id DESC LIMIT ? OFFSET ?",
        (*params, HISTORY_PAGE_SIZE + 1, (page - 1) * HISTORY_PAGE_SIZE),
    ).fetchall()

    return jsonify(
        ok=True,
        page=page,
        has_more=len(rows) > HISTORY_PAGE_SIZE,
        events=[event_to_json(row) for row in rows[:HISTORY_PAGE_SIZE]],
    )


# ---------- Paramètres ----------

def get_badge_status(db):
    """Badge et mode enregistrement, pour parametres.js."""
    badge = badges.current_badge(db)
    return {
        "badge": None if badge is None else {
            "id": badge["id"],
            "uid": badges.format_uid(badge["uid"]),
            "active": bool(badge["active"]),
            "associated_at": to_iso(badge["created_at"]),
        },
        "enroll": {"seconds_left": round(badges.enroll_seconds_left(db), 1)},
    }


def settings_response(db, message, ok=True, http_status=200, triggered=False):
    """Réponse des actions sur le badge : message et état à jour de l'écran.
    Termine la transaction, puis envoie l'alerte si le PIN a déclenché l'alarme."""
    body = {"ok": ok, "message": message, "status": get_badge_status(db)}
    db.commit()
    if triggered:
        emails.send_intrusion_alert(g.user, INTRUSION_PIN_REASON)
    return jsonify(body), http_status


def check_presence_limit(text):
    """Renvoie (secondes, '') si la durée est correcte, sinon (None, message d'erreur)."""
    message = f"Saisissez un nombre entier entre {PRESENCE_MIN} et {PRESENCE_MAX} secondes."
    text = (text or "").strip()
    if not text.isdigit():
        return None, message
    seconds = int(text)
    if not PRESENCE_MIN <= seconds <= PRESENCE_MAX:
        return None, message
    return seconds, ""


@app.get("/parametres")
@login_required
def settings_page():
    db = database.get_db()
    presence = db.execute("SELECT presence_limit_seconds FROM settings WHERE id = 1").fetchone()[0]
    return render_template("parametres.html", badge_status=get_badge_status(db),
                           presence_limit=presence,
                           presence_min=PRESENCE_MIN, presence_max=PRESENCE_MAX)


@app.get("/parametres/badge/status")
@api_login_required
def badge_status():
    return jsonify(get_badge_status(database.get_db()))


@app.post("/parametres/badge/toggle")
@api_login_required
def badge_toggle():
    db = database.get_db()
    wanted = request.form.get("active")
    if wanted not in ("0", "1"):
        return jsonify(ok=False, message="Demande non valide."), 400
    wanted = wanted == "1"

    db.execute("BEGIN IMMEDIATE")
    badge = badges.current_badge(db)
    if badge is None:
        return settings_response(db, "Aucun badge associé.", False, 404)

    result = verify_pin(db, g.user, request.form.get("pin", "").strip())
    if not result.ok:
        return settings_response(db, result.error, False, result.http_status, result.triggered)

    if bool(badge["active"]) == wanted:
        return settings_response(db, "Le badge est déjà " + ("actif." if wanted else "désactivé."))
    db.execute("UPDATE badge SET active = ? WHERE id = ?", (int(wanted), badge["id"]))
    add_event(db, "settings_change", g.user["id"], "Badge réactivé" if wanted else "Badge désactivé")
    return settings_response(db, "Badge réactivé." if wanted else "Badge désactivé.")


@app.post("/parametres/badge/enroll")
@api_login_required
def badge_enroll():
    db = database.get_db()
    db.execute("BEGIN IMMEDIATE")
    result = verify_pin(db, g.user, request.form.get("pin", "").strip())
    if not result.ok:
        return settings_response(db, result.error, False, result.http_status, result.triggered)

    # Mode enregistrement : le prochain badge scanné remplacera l'ancien (voir badges.py)
    db.execute(
        "UPDATE settings SET badge_enroll_until = ?, badge_enroll_user_id = ? WHERE id = 1",
        (to_db(utc_now() + badges.ENROLL_DURATION), g.user["id"]),
    )
    return settings_response(db, "Passez le nouveau badge devant le lecteur…")


@app.post("/parametres/presence")
@api_login_required
def presence_limit():
    seconds, error = check_presence_limit(request.form.get("seconds"))
    if error:
        return jsonify(ok=False, message=error), 400

    db = database.get_db()
    db.execute("BEGIN IMMEDIATE")
    current = db.execute("SELECT presence_limit_seconds FROM settings WHERE id = 1").fetchone()[0]
    if current != seconds:
        db.execute("UPDATE settings SET presence_limit_seconds = ? WHERE id = 1", (seconds,))
        add_event(db, "settings_change", g.user["id"], f"Durée de présence modifiée : {seconds} s")
    db.commit()
    return jsonify(ok=True, message=f"Durée enregistrée : {seconds} s.", seconds=seconds)


# ---------- API de la carte ESP32 ----------
# La carte s'identifie avec l'en-tête « X-Board-Token », égal à BOARD_TOKEN du .env.
# Chaque appel compte comme un signe de vie (carte « connectée » sur l'accueil).

def board_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        expected = os.environ.get("BOARD_TOKEN", "").strip()
        if not expected:
            app.logger.warning("API de la carte refusée : BOARD_TOKEN absent du .env")
            return jsonify(ok=False, error="BOARD_TOKEN absent du .env du serveur"), 503
        given = request.headers.get("X-Board-Token", "")
        # Comparaison en temps constant : la durée ne révèle rien du jeton
        if not hmac.compare_digest(given.encode(), expected.encode()):
            return jsonify(ok=False, error="Jeton de la carte invalide"), 401
        db = database.get_db()
        db.execute("UPDATE settings SET last_board_contact = ? WHERE id = 1", (to_db(utc_now()),))
        db.commit()
        return view(*args, **kwargs)
    return wrapped


def board_json():
    """Corps JSON envoyé par la carte (dictionnaire vide s'il est absent ou invalide)."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def board_state(db):
    """Ce que la carte doit savoir pour se synchroniser avec l'app."""
    settings = db.execute(
        "SELECT alarm_active, presence_limit_seconds FROM settings WHERE id = 1"
    ).fetchone()
    alert = get_alert(db)
    return {
        "alarm_active": bool(settings["alarm_active"]),
        "alarm_ringing": alert["alarm_ringing"],
        "stop_available_in": alert["stop_available_in"],
        "ringing_reason": alert["ringing_reason"],
        "presence_limit_seconds": settings["presence_limit_seconds"],
        "enroll_mode": badges.enroll_seconds_left(db) > 0,
    }


def board_response(db, result, message, **extra):
    return jsonify(ok=True, result=result, message=message, **extra, **board_state(db))


@app.get("/api/etat")
@board_required
def api_state():
    """Lu par la carte toutes les 2 secondes."""
    return jsonify(ok=True, **board_state(database.get_db()))


@app.post("/api/badge")
@board_required
def api_badge():
    """Badge passé devant le lecteur. Le serveur décide, la carte affiche le résultat :
    - mode enregistrement (Paramètres) : le badge devient le badge du système ;
    - badge inconnu ou désactivé : refusé ;
    - alarme qui sonne depuis moins de 5 s : « wait » (règle des 5 secondes) ;
    - alarme activée ou qui sonne : désactivée (entrée par badge, porte ouverte) ;
    - alarme désactivée : activée."""
    uid = badges.normalize_uid(str(board_json().get("uid", "")))
    if uid is None:
        return jsonify(ok=False, error="UID de badge non valide"), 400

    db = database.get_db()
    if badges.handle_scan(db, uid) == "enrolled":  # termine sa propre transaction
        return board_response(db, "enrolled", "Badge associé")

    db.execute("BEGIN IMMEDIATE")
    badge = db.execute("SELECT user_id, active FROM badge WHERE uid = ?", (uid,)).fetchone()
    if badge is None or not badge["active"]:
        db.rollback()
        return board_response(db, "refused", "Badge inconnu" if badge is None else "Badge désactivé")

    ringing, _, wait = ringing_state(db)
    if ringing and wait > 0:
        db.rollback()
        return board_response(db, "wait", wait_message(wait), seconds=math.ceil(wait))

    active = db.execute("SELECT alarm_active FROM settings WHERE id = 1").fetchone()[0]
    user_id = badge["user_id"]
    if active or ringing:
        db.execute("UPDATE settings SET alarm_active = 0, alarm_ringing = 0, "
                   "alarm_ringing_since = NULL WHERE id = 1")
        details = f"Badge, {DOOR_NOTE}"
        if ringing:
            details += f" · {RINGING_STOPPED_NOTE}"
        add_event(db, "badge_entry", user_id, details)
        db.commit()
        user = db.execute("SELECT id, name FROM users WHERE id = ?", (user_id,)).fetchone() if user_id else None
        if user:
            emails.send_entry_confirmation(user, method="badge")
        return board_response(db, "disarmed", "Alarme désactivée")

    db.execute("UPDATE settings SET alarm_active = 1 WHERE id = 1")
    add_event(db, "alarm_on", user_id, "Badge RFID")
    db.commit()
    return board_response(db, "armed", "Alarme activée")


@app.post("/api/intrusion")
@board_required
def api_intrusion():
    """Intrusion détectée par la carte (PIR : mouvement dans la pièce alarme activée)."""
    cause = str(board_json().get("cause", ""))
    cause = "".join(ch for ch in cause if ch.isprintable()).strip()[:100] or "Intrusion détectée"

    db = database.get_db()
    db.execute("BEGIN IMMEDIATE")
    settings = db.execute("SELECT alarm_active, alarm_ringing FROM settings WHERE id = 1").fetchone()
    if not settings["alarm_active"]:
        db.rollback()
        return board_response(db, "ignored", "Alarme désactivée")
    if settings["alarm_ringing"]:
        db.rollback()
        return board_response(db, "already", "L'alarme sonne déjà")

    db.execute("UPDATE settings SET alarm_ringing = 1, alarm_ringing_since = ? WHERE id = 1",
               (database.to_db_precise(utc_now()),))
    add_event(db, "intrusion", None, cause)
    db.commit()
    emails.send_intrusion_alert(None, cause)
    return board_response(db, "ringing", "Alarme déclenchée")


@app.post("/api/presence")
@board_required
def api_presence():
    """Quelqu'un reste devant la porte plus longtemps que presence_limit_seconds.
    Comme le laser de la carte, ne compte que lorsque l'alarme est activée."""
    db = database.get_db()
    db.execute("BEGIN IMMEDIATE")
    settings = db.execute(
        "SELECT alarm_active, presence_limit_seconds FROM settings WHERE id = 1"
    ).fetchone()
    if not settings["alarm_active"]:
        db.rollback()
        return board_response(db, "ignored", "Alarme désactivée")
    limit = settings["presence_limit_seconds"]
    recent = db.execute(
        "SELECT 1 FROM events WHERE type = 'suspicious_presence' AND created_at > ? LIMIT 1",
        (to_db(utc_now() - PRESENCE_REPEAT),),
    ).fetchone()
    if recent:
        db.rollback()
        return board_response(db, "ignored", "Présence déjà signalée")
    add_event(db, "suspicious_presence", None, f"Plus de {limit} s devant la porte")
    db.commit()
    return board_response(db, "reported", "Présence signalée")


if __name__ == "__main__":
    # APP_HOST=0.0.0.0 (dans le .env) rend le serveur joignable par la carte sur le WiFi.
    # Le mode debug permet d'exécuter du code depuis le navigateur en cas d'erreur :
    # il n'est activé que si le serveur reste limité à cet ordinateur.
    host = os.environ.get("APP_HOST", "").strip() or "127.0.0.1"
    port = int(os.environ.get("APP_PORT", "").strip() or 5000)
    app.run(host=host, port=port, debug=host in ("127.0.0.1", "localhost"))
